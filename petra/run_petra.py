#!/usr/bin/env python3
"""CLI entrypoint for PETRa Multilingual Audio Automation (native AGY audio workflow)."""

from __future__ import annotations

import argparse
from pathlib import Path

from petra.config import CONFIG_DEFAULT_PATH, load_config
from petra.inference import check_native_backend_ready
from petra.pipeline import RunSummary, run_pipeline


def _print_summary(summary: RunSummary) -> None:
    print("\n=== PETRa Run Summary ===")
    print(f"Run ID: {summary.run_id}")
    print(f"Batches: {summary.batches_count}")
    if summary.enumeration_incomplete_batches:
        print(
            "Enumeration warnings (total unknown/incomplete): "
            + ", ".join(summary.enumeration_incomplete_batches)
        )
    print(
        f"Discovered entries: {summary.discovered_audio} "
        f"(non-audio entries: {summary.ignored_non_audio})"
    )
    print(
        f"Downloaded OK: {summary.downloaded_ok} | "
        f"Download failures: {summary.download_failures} | "
        f"Audio analysis failures: {summary.analysis_failures}"
    )
    print(f"Identical-SHA256 duplicates detected: {summary.duplicates_detected}")
    print(f"Verified cache reused: {summary.cache_reused}")
    print(
        f"Completed: {summary.processed_completed} | "
        f"Pending native listen: {summary.pending_native_listen} | "
        f"Accepted: {summary.accepted_count} | "
        f"Problem: {summary.problem_count} | "
        f"Hold for review: {summary.hold_count} | "
        f"Failed: {summary.failed_reports} | "
        f"AUDIO NOT VERIFIED: {summary.unverified_audio_count}"
    )
    print(f"Validation issues: {len(summary.validation_errors)}")
    for err in summary.validation_errors[:10]:
        print(f"  - {err}")
    if summary.docx_path:
        print(f"Combined DOCX: {summary.docx_path}")
        print(
            "Download tip: Right-click the DOCX file in Codespaces Explorer -> Download..."
        )
    if summary.master_docx_path:
        print(f"Master All-Batches DOCX (updated): {summary.master_docx_path}")
    if summary.audit_json_path:
        print(f"Audit JSON: {summary.audit_json_path}")
    if summary.audit_summary_path:
        print(f"Audit Summary: {summary.audit_summary_path}")
    if summary.drive_upload:
        print(
            f"Drive Upload: {summary.drive_upload.web_view_link} "
            f"(ID: {summary.drive_upload.file_id}, bytes: {summary.drive_upload.size_bytes})"
        )
    if summary.notice:
        print(f"Notice: {summary.notice}")
    if summary.resume_command:
        print(f"Resume command: {summary.resume_command}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="PETRa Multilingual Audio Transcription and Evaluation Pipeline (Native AGY)"
    )
    parser.add_argument(
        "--links",
        nargs="+",
        help="Google Drive batch folder URLs (or natural-language text containing URLs).",
    )
    parser.add_argument(
        "--resume",
        help="Resume an existing run by run_id (or 'latest').",
    )
    parser.add_argument(
        "--evaluations-json",
        type=Path,
        help="Optional JSON file of verified native AGY audio evaluations to validate & export.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=CONFIG_DEFAULT_PATH,
        help="Path to project configuration JSON (default: config/project.json).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Output directory for combined DOCX (default: output/).",
    )
    parser.add_argument(
        "--output-mode",
        choices=["CODESPACE", "GOOGLE_DRIVE", "BOTH"],
        help="Override configured output mode.",
    )
    parser.add_argument(
        "--drive-output-folder",
        help="Authorized writable Google Drive destination folder URL/ID.",
    )
    parser.add_argument("--language", help="Override expected batch language.")
    parser.add_argument(
        "--language-basis",
        choices=[
            "user_instruction",
            "tool_selection",
            "metadata",
            "provisional_inference",
            "unconfirmed",
        ],
        help="Basis for expected language.",
    )
    parser.add_argument(
        "--workflow",
        choices=["core", "marked_speech"],
        help="Override workflow mode.",
    )
    parser.add_argument(
        "--save-config",
        action="store_true",
        help="Persist CLI overrides into config/project.json for future runs.",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="Enumerate, download, deduplicate, and run local acoustic analysis + low-RMS slices.",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Verify native AGY backend readiness and exit (no external API keys required).",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry previously failed clips when resuming.",
    )

    args = parser.parse_args()

    if args.preflight_only:
        cfg = load_config(args.config)
        res = check_native_backend_ready(cfg)
        print(f"Native backend ready: {res}")
        return 0

    if not args.links and not args.resume:
        parser.error("Provide --links URL [URL ...] or --resume RUN_ID (or --preflight-only).")

    overrides = {
        "expected_language": args.language,
        "language_basis": args.language_basis,
        "workflow": args.workflow,
        "output_mode": args.output_mode,
        "drive_output_folder": args.drive_output_folder,
    }

    summary = run_pipeline(
        links=args.links,
        resume_run_id=args.resume,
        evaluations_json=args.evaluations_json,
        config_path=args.config,
        output_dir=args.output_dir,
        cfg_overrides=overrides,
        save_overrides=args.save_config,
        prepare_only=args.prepare_only,
        retry_failed=args.retry_failed,
    )
    _print_summary(summary)

    if summary.validation_errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
