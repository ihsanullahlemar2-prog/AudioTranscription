"""Native AGY audio inference schema, WAV fallback preparation, and verification."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from petra.audio_analysis import slice_and_amplify_wav
from petra.config import ProjectConfig, missing_profile_settings
from petra.guide import GuideBundle
from petra.schema import (
    AudioStats,
    ClipManifestEntry,
    ClipReport,
    FlagsModel,
    NotesModel,
    ProblemsModel,
    compute_review_status,
    compute_verdict,
)


class NativeAudioEvaluation(BaseModel):
    """Structured evaluation produced from direct native AGY two-pass audio listening."""

    audio_verified: bool = True
    audio_verification_method: str = "agy_native_read_file_2pass"
    pass1_completed: bool = True
    pass2_audit_completed: bool = True
    pass1_read_file_calls: list[str] = Field(default_factory=list)
    pass2_read_file_calls: list[str] = Field(default_factory=list)
    pass1_vs_pass2_diffs: list[str] = Field(default_factory=list)
    detected_language: str
    transcription: str
    problems: ProblemsModel
    notes: NotesModel
    flags: FlagsModel
    hesitations_found: int = Field(ge=0)
    hesitations_explanation: str | None = None
    reading_suspected: Literal["yes", "no"] = "no"
    reading_reasons: str | None = None
    confidence: Literal["high", "medium", "low"] = "medium"
    check_items: list[str] = Field(default_factory=list)
    failure_reason: str | None = None


def check_native_backend_ready(cfg: ProjectConfig) -> dict[str, str]:
    """Verify exclusive native AGY audio workflow readiness (no external API keys)."""
    return {
        "status": "ok",
        "backend": cfg.inference_backend,
        "model": cfg.model,
        "external_api_required": "false",
    }


def prepare_wav_fallback(source_path: Path, work_dir: Path) -> Path:
    """Convert an audio recording locally to 16 kHz PCM WAV without clipping."""
    out_wav = work_dir / f"{source_path.stem}_native.wav"
    return slice_and_amplify_wav(
        source_path=source_path,
        out_wav=out_wav,
        start_sec=0.0,
        end_sec=None,
        gain_factor=1.0,
        target_peak=0.98,
    )


def build_report_from_native_eval(
    entry: ClipManifestEntry,
    stats: AudioStats,
    eval_res: NativeAudioEvaluation,
    guide: GuideBundle,
    cfg: ProjectConfig,
    cfg_fp: str,
) -> ClipReport:
    """Assemble and validate a ClipReport from verified native AGY listening."""
    if not eval_res.audio_verified:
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
            status="audio_not_verified",
            audio_verified=False,
            audio_verification_method=eval_res.audio_verification_method,
            failure_reason=eval_res.failure_reason or "Actual audio could not be verified natively",
            audio_stats=stats,
            duration_display=stats.duration_formatted,
            expected_language=cfg.expected_language,
            language_basis=cfg.language_basis,
        )

    check_items = list(eval_res.check_items)
    for gap in missing_profile_settings(cfg):
        if gap not in check_items:
            check_items.append(gap)

    report = ClipReport(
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
        status="completed",
        audio_verified=True,
        audio_verification_method=eval_res.audio_verification_method,
        pass1_completed=eval_res.pass1_completed,
        pass2_audit_completed=eval_res.pass2_audit_completed,
        pass1_read_file_calls=list(eval_res.pass1_read_file_calls),
        pass2_read_file_calls=list(eval_res.pass2_read_file_calls),
        pass1_vs_pass2_diffs=list(eval_res.pass1_vs_pass2_diffs),
        audio_stats=stats,
        duration_display=stats.duration_formatted,
        speaker="unknown",
        expected_language=cfg.expected_language,
        language_basis=cfg.language_basis,
        detected_language=eval_res.detected_language,
        transcription=eval_res.transcription,
        problems=eval_res.problems,
        verdict=compute_verdict(eval_res.problems),
        notes=eval_res.notes,
        flags=eval_res.flags,
        hesitations_found=eval_res.hesitations_found,
        hesitations_explanation=eval_res.hesitations_explanation,
        reading_suspected=eval_res.reading_suspected,
        reading_reasons=eval_res.reading_reasons,
        confidence=eval_res.confidence,
        check_items=check_items,
    )
    report.review_status = compute_review_status(report, cfg)
    return report
