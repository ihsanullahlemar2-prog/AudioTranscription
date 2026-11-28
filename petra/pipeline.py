"""End-to-end PETRa batch orchestration using exclusive native AGY audio workflow."""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from petra.audio_analysis import analyze_audio_file, slice_and_amplify_wav
from petra.checkpoints import BatchManifest, CheckpointStore, RunManifest
from petra.config import (
    ProjectConfig,
    config_fingerprint,
    load_config,
    save_config,
    save_language_profile,
    switch_language_isolated,
)
from petra.docx_export import export_combined_docx, update_master_combined_docx
from petra.downloader import (
    BatchDiscovery,
    download_batch_entries,
    enumerate_drive_folder,
    extract_drive_folder_ids,
    mark_content_duplicates,
)
from petra.drive_upload import DriveUploadResult, upload_docx_to_drive
from petra.guide import GuideBundle, load_or_extract_guide
from petra.inference import (
    NativeAudioEvaluation,
    build_report_from_native_eval,
    check_native_backend_ready,
)
from petra.schema import (
    ClipManifestEntry,
    ClipReport,
    validate_clip_report,
)


@dataclass
class RunSummary:
    """Operational summary without exposing transcripts or PII."""

    run_id: str
    batches_count: int
    enumeration_incomplete_batches: list[str]
    discovered_audio: int
    ignored_non_audio: int
    downloaded_ok: int
    download_failures: int
    analysis_failures: int
    duplicates_detected: int
    cache_reused: int
    processed_completed: int
    pending_native_listen: int
    accepted_count: int
    problem_count: int
    hold_count: int
    failed_reports: int
    unverified_audio_count: int
    validation_errors: list[str]
    docx_path: str | None
    audit_json_path: str | None
    audit_summary_path: str | None
    drive_upload: DriveUploadResult | None
    notice: str | None
    resume_command: str | None
    master_docx_path: str | None = None


def generate_run_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{ts}_{secrets.token_hex(3)}"


def _to_batch_manifest(b: BatchDiscovery) -> BatchManifest:
    return BatchManifest(
        batch_order=b.batch_order,
        batch_id=b.batch_id,
        batch_name=b.batch_name,
        source_url=b.source_url,
        enumeration_complete=b.enumeration_complete,
        enumeration_warning=b.enumeration_warning,
        order_basis=b.order_basis,
        ignored_non_audio=b.ignored_non_audio,
        entries=b.entries,
    )


def _from_batch_manifest(b: BatchManifest) -> BatchDiscovery:
    return BatchDiscovery(
        batch_order=b.batch_order,
        batch_id=b.batch_id,
        batch_name=b.batch_name,
        source_url=b.source_url,
        enumeration_complete=b.enumeration_complete,
        enumeration_warning=b.enumeration_warning,
        order_basis=b.order_basis,
        ignored_non_audio=b.ignored_non_audio,
        entries=b.entries,
    )


def _build_failed_report(
    entry: ClipManifestEntry,
    reason: str,
    guide: GuideBundle,
    cfg: ProjectConfig,
    cfg_fp: str,
) -> ClipReport:
    return ClipReport(
        source_id=entry.source_id,
        batch_name=entry.batch_name,
        batch_id=entry.batch_id,
        batch_order=entry.batch_order,
        discovery_order=entry.discovery_order,
        original_filename=entry.original_filename,
        local_path=entry.local_path,
        sha256=entry.sha256,
        bytes_size=entry.bytes_size,
        duplicate_of_source_id=entry.duplicate_of_source_id,
        guide_sha256=guide.docx_sha256,
        guide_version=guide.version,
        model=cfg.model,
        config_fingerprint=cfg_fp,
        status="failed",
        audio_verified=False,
        failure_reason=reason,
    )


def run_pipeline(
    links: list[str] | None = None,
    resume_run_id: str | None = None,
    evaluations_json: Path | None = None,
    config_path: Path = Path("config/project.json"),
    output_dir: Path = Path("output"),
    input_dir: Path = Path("input"),
    work_dir: Path = Path("work"),
    checkpoints_dir: Path = Path("checkpoints"),
    logs_dir: Path = Path("logs"),
    guide_docx: Path = Path("PETRa_Multilingual_Guide_v2.docx"),
    cfg_overrides: dict[str, Any] | None = None,
    save_overrides: bool = False,
    prepare_only: bool = False,
    retry_failed: bool = False,
) -> RunSummary:
    """Execute or resume a PETRa batch using exclusive native AGY audio processing."""
    guide = load_or_extract_guide(docx_path=guide_docx)
    cfg = load_config(config_path)

    if cfg_overrides:
        new_lang = cfg_overrides.get("expected_language")
        new_basis = cfg_overrides.get("language_basis") or cfg.language_basis
        if new_lang:
            cfg = switch_language_isolated(cfg, new_lang, new_basis)
        merged = cfg.model_dump()
        for k, v in cfg_overrides.items():
            if v is not None:
                merged[k] = v
        cfg = ProjectConfig.model_validate(merged)
        if save_overrides:
            save_config(cfg, config_path)
            save_language_profile(cfg)

    check_native_backend_ready(cfg)
    cfg_fp = config_fingerprint(cfg, guide.docx_sha256)

    if resume_run_id:
        if resume_run_id == "latest":
            candidates = sorted(
                [p for p in checkpoints_dir.iterdir() if p.is_dir() and p.name != "cache"],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if not candidates:
                raise FileNotFoundError("No previous runs found to resume in checkpoints/.")
            run_id = candidates[0].name
        else:
            run_id = resume_run_id
        store = CheckpointStore(checkpoints_dir, logs_dir, run_id)
        manifest = store.load_manifest()
        if manifest is None:
            raise FileNotFoundError(f"Manifest not found for run '{run_id}'.")
        batches = [_from_batch_manifest(b) for b in manifest.batches]
        duplicates_map = dict(manifest.duplicates_map)
    else:
        if not links:
            raise ValueError("Provide --links URL(s) or --resume RUN_ID.")
        parsed = extract_drive_folder_ids(links)
        if not parsed:
            raise ValueError("No valid Google Drive folder URLs or IDs found in --links input.")
        run_id = generate_run_id()
        store = CheckpointStore(checkpoints_dir, logs_dir, run_id)

        batches = []
        for idx, (fid, url) in enumerate(parsed, start=1):
            print(f"[Discovery] Enumerating batch {idx}/{len(parsed)} ({fid})...")
            b = enumerate_drive_folder(fid, url, batch_order=idx, max_retries=cfg.max_retries)
            print(
                f"  -> Batch '{b.batch_name}': {len(b.entries)} entry/entries"
                + (f", {len(b.ignored_non_audio)} non-audio" if b.ignored_non_audio else "")
            )
            if not b.enumeration_complete and b.enumeration_warning:
                print(f"  WARNING: {b.enumeration_warning}")
            batches.append(b)

        run_input_dir = input_dir / run_id
        for b in batches:
            print(f"[Download] Downloading batch '{b.batch_name}' ({len(b.entries)} items)...")
            download_batch_entries(b, run_input_dir, max_retries=cfg.max_retries)

        duplicates_map = mark_content_duplicates(batches)
        manifest = RunManifest(
            run_id=run_id,
            created_utc=datetime.now(timezone.utc).isoformat(),
            guide_sha256=guide.docx_sha256,
            guide_version=guide.version,
            config_fingerprint=cfg_fp,
            batches=[_to_batch_manifest(b) for b in batches],
            duplicates_map=duplicates_map,
        )
        store.save_manifest(manifest)
        store.log_event(
            "discovery_complete",
            {
                "batches": len(batches),
                "total_entries": sum(len(b.entries) for b in batches),
                "duplicates": len(duplicates_map),
            },
        )

    # Phase 2: Local acoustic pre-inspection + low-RMS Pass-2 slice preparation
    audio_stats_by_key: dict[tuple[int, int, str], Any] = {}
    download_failures = 0
    analysis_failures = 0
    downloaded_ok = 0

    for b in batches:
        for entry in b.entries:
            key = (entry.batch_order, entry.discovery_order, entry.source_id)
            if entry.download_error or not entry.local_path:
                download_failures += 1
                continue
            downloaded_ok += 1
            existing_ckpt = store.load_clip(
                entry.batch_order, entry.discovery_order, entry.source_id, cfg_fp
            )
            if existing_ckpt and existing_ckpt.audio_stats:
                audio_stats_by_key[key] = existing_ckpt.audio_stats
                continue
            try:
                stats = analyze_audio_file(Path(entry.local_path))
                audio_stats_by_key[key] = stats
                if stats.rms_dbfs < cfg.low_rms_trigger_dbfs:
                    slice_and_amplify_wav(
                        Path(entry.local_path),
                        work_dir / run_id / "low_rms_4x" / f"b{entry.batch_order}_{entry.discovery_order:02d}_{entry.original_filename}.wav",
                        gain_factor=4.0,
                    )
                pending_rep = ClipReport(
                    source_id=entry.source_id,
                    batch_name=entry.batch_name,
                    batch_id=entry.batch_id,
                    batch_order=entry.batch_order,
                    discovery_order=entry.discovery_order,
                    original_filename=entry.original_filename,
                    local_path=entry.local_path,
                    sha256=entry.sha256,
                    bytes_size=entry.bytes_size,
                    duplicate_of_source_id=entry.duplicate_of_source_id,
                    guide_sha256=guide.docx_sha256,
                    guide_version=guide.version,
                    model=cfg.model,
                    config_fingerprint=cfg_fp,
                    status="pending",
                    audio_verified=False,
                    audio_stats=stats,
                    duration_display=stats.duration_formatted,
                    expected_language=cfg.expected_language,
                    language_basis=cfg.language_basis,
                )
                store.save_clip(pending_rep)
            except Exception as exc:
                analysis_failures += 1
                fail_rep = _build_failed_report(
                    entry, f"Audio decode/validation failed: {exc}", guide, cfg, cfg_fp
                )
                store.save_clip(fail_rep)

    all_entries = [e for b in batches for e in b.entries]
    ignored_non_audio = sum(len(b.ignored_non_audio) for b in batches)
    enum_incomplete = [b.batch_name for b in batches if not b.enumeration_complete]

    # Optional ingestion of verified native AGY evaluations JSON
    native_evals_map: dict[str, NativeAudioEvaluation] = {}
    if evaluations_json and evaluations_json.exists():
        raw_evals = json.loads(evaluations_json.read_text(encoding="utf-8"))
        for key_id, payload in raw_evals.items():
            native_evals_map[key_id] = NativeAudioEvaluation.model_validate(payload)

    reports_by_key: dict[tuple[int, int, str], ClipReport] = {}
    pending_native_listen = 0
    cache_reused = 0

    for entry in all_entries:
        key = (entry.batch_order, entry.discovery_order, entry.source_id)
        if entry.download_error or not entry.local_path:
            fail_rep = _build_failed_report(
                entry, entry.download_error or "Download failed", guide, cfg, cfg_fp
            )
            store.save_clip(fail_rep)
            reports_by_key[key] = fail_rep
            continue

        # Check supplied native evaluation by source_id or batch/order key
        supplied = native_evals_map.get(entry.source_id) or native_evals_map.get(
            f"b{entry.batch_order}_{entry.discovery_order}"
        )
        if supplied is not None and key in audio_stats_by_key:
            rep = build_report_from_native_eval(
                entry=entry,
                stats=audio_stats_by_key[key],
                eval_res=supplied,
                guide=guide,
                cfg=cfg,
                cfg_fp=cfg_fp,
            )
            store.save_clip(rep)
            reports_by_key[key] = rep
            continue

        existing = store.load_clip(
            entry.batch_order, entry.discovery_order, entry.source_id, cfg_fp
        )
        if existing is not None:
            if existing.status in ("completed", "audio_not_verified"):
                reports_by_key[key] = existing
                continue
            if existing.status == "failed" and not retry_failed:
                reports_by_key[key] = existing
                continue

        if entry.sha256:
            cached = store.load_cached_by_sha256(
                entry.sha256, cfg_fp, guide.docx_sha256, cfg.model
            )
            if cached is not None and cached.audio_verified:
                cloned = cached.model_copy(
                    update={
                        "source_id": entry.source_id,
                        "batch_name": entry.batch_name,
                        "batch_id": entry.batch_id,
                        "batch_order": entry.batch_order,
                        "discovery_order": entry.discovery_order,
                        "original_filename": entry.original_filename,
                        "local_path": entry.local_path,
                        "duplicate_of_source_id": entry.duplicate_of_source_id,
                        "reused_from_sha256": entry.sha256,
                    }
                )
                store.save_clip(cloned)
                reports_by_key[key] = cloned
                cache_reused += 1
                continue

        pending_native_listen += 1

    if prepare_only or pending_native_listen > 0:
        notice = (
            f"{pending_native_listen} clip(s) prepared locally for native AGY read_file listening "
            "(no external API key used). Complete native listening and re-run with --evaluations-json or --resume."
            if pending_native_listen > 0
            else "Prepared local audio & manifest (--prepare-only)."
        )
        return RunSummary(
            run_id=run_id,
            batches_count=len(batches),
            enumeration_incomplete_batches=enum_incomplete,
            discovered_audio=len(all_entries),
            ignored_non_audio=ignored_non_audio,
            downloaded_ok=downloaded_ok,
            download_failures=download_failures,
            analysis_failures=analysis_failures,
            duplicates_detected=len(duplicates_map),
            cache_reused=cache_reused,
            processed_completed=sum(1 for r in reports_by_key.values() if r.status == "completed"),
            pending_native_listen=pending_native_listen,
            accepted_count=0,
            problem_count=0,
            hold_count=0,
            failed_reports=download_failures + analysis_failures,
            unverified_audio_count=sum(
                1 for r in reports_by_key.values() if r.status == "audio_not_verified"
            ),
            validation_errors=[],
            docx_path=None,
            audit_json_path=None,
            audit_summary_path=None,
            drive_upload=None,
            notice=notice,
            resume_command=f".venv/bin/python run_petra.py --resume {run_id}",
            master_docx_path=None,
        )

    validation_errors: list[str] = []
    for entry in all_entries:
        key = (entry.batch_order, entry.discovery_order, entry.source_id)
        rep = reports_by_key.get(key)
        if rep is None:
            validation_errors.append(f"Missing report for {entry.original_filename}")
            continue
        for err in validate_clip_report(rep, cfg):
            validation_errors.append(f"{entry.original_filename}: {err}")

    if len(reports_by_key) != len(all_entries):
        validation_errors.append(
            f"Reconciliation mismatch: discovered={len(all_entries)} != reports={len(reports_by_key)}"
        )

    if validation_errors:
        raise ValueError(
            "Pipeline validation failed (two-pass audit / schema / count reconciliation):\n"
            + "\n".join(validation_errors)
        )

    docx_batches = [BatchManifest(**_to_batch_manifest(b).model_dump()) for b in batches]
    docx_path = export_combined_docx(
        batches=docx_batches,
        reports_by_key=reports_by_key,
        expected_language=cfg.expected_language,
        run_id=run_id,
        output_dir=output_dir,
    )
    master_docx_out: Path | None = None
    if cfg.master_docx_path:
        master_docx_out = update_master_combined_docx(
            master_path=Path(cfg.master_docx_path),
            new_batches=docx_batches,
            reports_by_key=reports_by_key,
        )

    completed_reps = [r for r in reports_by_key.values() if r.status == "completed"]
    failed_reps = [r for r in reports_by_key.values() if r.status == "failed"]
    unverified_reps = [r for r in reports_by_key.values() if r.status == "audio_not_verified"]
    accepted_cnt = sum(1 for r in completed_reps if r.verdict == "Accepted")
    problem_cnt = sum(1 for r in completed_reps if r.verdict and r.verdict.startswith("Problem:"))
    hold_cnt = sum(1 for r in completed_reps if r.review_status.startswith("Hold for review:"))

    audit_records = []
    changed_clips = 0
    for entry in all_entries:
        key = (entry.batch_order, entry.discovery_order, entry.source_id)
        rep = reports_by_key[key]
        if rep.pass1_vs_pass2_diffs:
            changed_clips += 1
        audit_records.append(
            {
                "filename": entry.original_filename,
                "batch_name": entry.batch_name,
                "batch_order": entry.batch_order,
                "discovery_order": entry.discovery_order,
                "source_id": entry.source_id,
                "sha256": rep.sha256,
                "status": rep.status,
                "audio_verified": rep.audio_verified,
                "pass1_completed": rep.pass1_completed,
                "pass2_audit_completed": rep.pass2_audit_completed,
                "pass1_read_file_calls": rep.pass1_read_file_calls,
                "pass2_read_file_calls": rep.pass2_read_file_calls,
                "pass1_vs_pass2_diffs": rep.pass1_vs_pass2_diffs,
                "measured_acoustic_stats": rep.audio_stats.model_dump() if rep.audio_stats else None,
                "verdict": rep.verdict,
                "confidence": rep.confidence,
                "review_status": rep.review_status,
                "check_items": rep.check_items,
            }
        )

    audit_json_path = output_dir / f"PETRa_Audit_{run_id}.json"
    audit_payload = {
        "audit_utc": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "backend": cfg.inference_backend,
        "expected_language": cfg.expected_language,
        "language_basis": cfg.language_basis,
        "require_two_pass_audit": cfg.require_two_pass_audit,
        "docx_path": str(docx_path),
        "metrics": {
            "discovered_entries": len(all_entries),
            "completed": len(completed_reps),
            "failed": len(failed_reps),
            "audio_not_verified": len(unverified_reps),
            "accepted": accepted_cnt,
            "problem": problem_cnt,
            "hold_for_review": hold_cnt,
            "pass1_vs_pass2_changed_clips": changed_clips,
            "pass1_vs_pass2_unchanged_clips": len(all_entries) - changed_clips,
        },
        "records": audit_records,
    }
    audit_json_path.write_text(json.dumps(audit_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    audit_summary_path = output_dir / f"PETRa_Audit_Summary_{run_id}.md"
    summary_lines = [
        f"# PETRa Two-Pass Native AGY Audit Summary ({run_id})",
        "",
        f"- **Expected Language**: `{cfg.expected_language}` (`{cfg.language_basis}`)",
        f"- **Backend**: `{cfg.inference_backend}` | **Two-pass enforced**: `{cfg.require_two_pass_audit}`",
        f"- **Reconciliation**: Discovered `{len(all_entries)}` = Completed `{len(completed_reps)}` + Failed `{len(failed_reps)}` + AUDIO NOT VERIFIED `{len(unverified_reps)}`",
        f"- **Verdicts**: Accepted `{accepted_cnt}` | Problem `{problem_cnt}` | Hold for review `{hold_cnt}`",
        f"- **Pass 1 vs Pass 2 Changed**: `{changed_clips}` / `{len(all_entries)}`",
        f"- **Combined DOCX**: `{docx_path}`",
        f"- **Audit JSON**: `{audit_json_path}`",
    ]
    audit_summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    drive_res: DriveUploadResult | None = None
    notice: str | None = None
    if cfg.output_mode in ("GOOGLE_DRIVE", "BOTH"):
        if not cfg.drive_output_folder:
            notice = (
                "output_mode includes GOOGLE_DRIVE but drive_output_folder is not configured. "
                f"Local DOCX preserved at {docx_path}."
            )
        else:
            try:
                drive_res = upload_docx_to_drive(
                    local_docx=docx_path,
                    destination_folder=cfg.drive_output_folder,
                    source_batch_ids={b.batch_id for b in batches},
                )
            except Exception as exc:
                notice = f"Drive upload failed (local DOCX preserved at {docx_path}): {exc}"

    store.log_event(
        "run_complete",
        {
            "processed_completed": len(completed_reps),
            "accepted": accepted_cnt,
            "problem": problem_cnt,
            "hold": hold_cnt,
            "failed": len(failed_reps),
            "audio_not_verified": len(unverified_reps),
            "validation_errors": len(validation_errors),
            "docx_path": str(docx_path),
            "audit_json_path": str(audit_json_path),
            "audit_summary_path": str(audit_summary_path),
        },
    )

    return RunSummary(
        run_id=run_id,
        batches_count=len(batches),
        enumeration_incomplete_batches=enum_incomplete,
        discovered_audio=len(all_entries),
        ignored_non_audio=ignored_non_audio,
        downloaded_ok=downloaded_ok,
        download_failures=download_failures,
        analysis_failures=analysis_failures,
        duplicates_detected=len(duplicates_map),
        cache_reused=cache_reused,
        processed_completed=len(completed_reps),
        pending_native_listen=0,
        accepted_count=accepted_cnt,
        problem_count=problem_cnt,
        hold_count=hold_cnt,
        failed_reports=len(failed_reps),
        unverified_audio_count=len(unverified_reps),
        validation_errors=validation_errors,
        docx_path=str(docx_path),
        audit_json_path=str(audit_json_path),
        audit_summary_path=str(audit_summary_path),
        drive_upload=drive_res,
        notice=notice,
        resume_command=None,
        master_docx_path=str(master_docx_out) if master_docx_out else None,
    )
