"""Structured schemas, deterministic verdict/review computation, formatting, and strict validation."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from petra.config import ProjectConfig
from petra.guide import (
    ALLOWED_STANDALONE_TAGS,
    CONFIDENCE_LEVELS,
    FLAG_LABELS,
    NOISE_SUBTYPES,
    NOTE_LABELS,
    PROBLEM_LABELS,
)

TIMESTAMP_PATTERN = re.compile(r"~?(?:(\d{1,2}):)?(\d{1,2}):(\d{2})")
TAG_PATTERN = re.compile(r"<[^>]+>")
SPEAKER_LABEL_PATTERN = re.compile(r"\(Speaker \d+\)")
BRACKET_TOKEN_PATTERN = re.compile(r"\[([^\[\]]+)\]")


class ChecklistItem(BaseModel):
    """Single yes/no evaluation field with structured timestamped evidence."""

    value: Literal["yes", "no"] = "no"
    evidence: str | None = None
    timestamps: list[str] = Field(default_factory=list)
    uncertain: bool = False


class NoiseFinding(ChecklistItem):
    """Noise item with allowed subtypes."""

    subtypes: list[Literal["Non-audible speech", "Animal", "Machine", "Other"]] = Field(
        default_factory=list
    )


class ProblemsModel(BaseModel):
    """Exact 8 PETRa local Problem fields in guide order."""

    unintelligible: ChecklistItem = Field(default_factory=ChecklistItem)
    music: ChecklistItem = Field(default_factory=ChecklistItem)
    audible_speech: ChecklistItem = Field(default_factory=ChecklistItem)
    silence_over_10_s: ChecklistItem = Field(default_factory=ChecklistItem)
    not_one_take: ChecklistItem = Field(default_factory=ChecklistItem)
    distorted: ChecklistItem = Field(default_factory=ChecklistItem)
    wrong_language: ChecklistItem = Field(default_factory=ChecklistItem)
    too_short: ChecklistItem = Field(default_factory=ChecklistItem)

    def ordered_items(self) -> list[tuple[str, ChecklistItem]]:
        return [
            ("Unintelligible", self.unintelligible),
            ("Music", self.music),
            ("Audible speech", self.audible_speech),
            ("Silence over 10 s", self.silence_over_10_s),
            ("Not one take", self.not_one_take),
            ("Distorted", self.distorted),
            ("Wrong language", self.wrong_language),
            ("Too short", self.too_short),
        ]


class NotesModel(BaseModel):
    """Exact 3 PETRa local Note fields in guide order."""

    pause_over_5_s: ChecklistItem = Field(default_factory=ChecklistItem)
    codeswitching: ChecklistItem = Field(default_factory=ChecklistItem)
    noise: NoiseFinding = Field(default_factory=NoiseFinding)

    def ordered_items(self) -> list[tuple[str, ChecklistItem]]:
        return [
            ("Pause over 5 s", self.pause_over_5_s),
            ("Codeswitching", self.codeswitching),
            ("Noise", self.noise),
        ]


class FlagsModel(BaseModel):
    """Exact 4 PETRa local Flag fields in guide order."""

    personal_info: ChecklistItem = Field(default_factory=ChecklistItem)
    offensive: ChecklistItem = Field(default_factory=ChecklistItem)
    copyrighted: ChecklistItem = Field(default_factory=ChecklistItem)
    public_figure: ChecklistItem = Field(default_factory=ChecklistItem)

    def ordered_items(self) -> list[tuple[str, ChecklistItem]]:
        return [
            ("Personal info", self.personal_info),
            ("Offensive", self.offensive),
            ("Copyrighted", self.copyrighted),
            ("Public figure", self.public_figure),
        ]


class AudioStats(BaseModel):
    """Deterministic FFmpeg/PyAV + VAD measurements for supporting evidence."""

    duration_seconds: float
    duration_formatted: str
    sample_rate: int
    channels: int
    codec: str
    decodable: bool
    peak_dbfs: float
    rms_dbfs: float
    clipping_ratio: float
    leading_silence_sec: float
    trailing_silence_sec: float
    max_speech_free_gap_sec: float
    speech_free_gaps_gt_5s: list[tuple[float, float]] = Field(default_factory=list)
    speech_free_gaps_gt_10s: list[tuple[float, float]] = Field(default_factory=list)
    speech_duration_sec: float = 0.0
    discontinuity_timestamps: list[float] = Field(default_factory=list)


class ClipManifestEntry(BaseModel):
    """Discovered source file entry preserved across runs."""

    source_id: str
    batch_name: str
    batch_id: str
    batch_order: int
    discovery_order: int
    original_filename: str
    relative_path: str
    local_path: str | None = None
    bytes_size: int | None = None
    sha256: str | None = None
    duplicate_of_source_id: str | None = None
    download_error: str | None = None


class ClipReport(BaseModel):
    """Complete structured report for one source recording."""

    source_id: str
    batch_name: str
    batch_id: str
    batch_order: int
    discovery_order: int
    original_filename: str
    local_path: str | None = None
    sha256: str | None = None
    bytes_size: int | None = None
    duplicate_of_source_id: str | None = None
    reused_from_sha256: str | None = None

    guide_sha256: str
    guide_version: str
    model: str
    config_fingerprint: str

    status: Literal["completed", "failed", "pending", "audio_not_verified"] = "pending"
    audio_verified: bool = True
    audio_verification_method: str | None = None
    pass1_completed: bool = False
    pass2_audit_completed: bool = False
    pass1_read_file_calls: list[str] = Field(default_factory=list)
    pass2_read_file_calls: list[str] = Field(default_factory=list)
    pass1_vs_pass2_diffs: list[str] = Field(default_factory=list)
    failure_reason: str | None = None
    audio_stats: AudioStats | None = None

    duration_display: str | None = None
    speaker: str = "unknown"
    expected_language: str = "unconfirmed"
    language_basis: str = "unconfirmed"
    detected_language: str | None = None
    transcription: str | None = None
    problems: ProblemsModel = Field(default_factory=ProblemsModel)
    verdict: str | None = None
    notes: NotesModel = Field(default_factory=NotesModel)
    flags: FlagsModel = Field(default_factory=FlagsModel)
    hesitations_found: int = 0
    hesitations_explanation: str | None = None
    reading_suspected: Literal["yes", "no"] = "no"
    reading_reasons: str | None = None
    confidence: Literal["high", "medium", "low"] = "medium"
    check_items: list[str] = Field(default_factory=list)
    review_status: str = "Hold for review: pending"


def format_timestamp(seconds: float, force_hms: bool = False) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    total_sec = max(0, int(round(seconds)))
    hours, rem = divmod(total_sec, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0 or force_hms:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def extract_timestamps_seconds(text: str) -> list[tuple[str, float]]:
    """Extract all MM:SS or HH:MM:SS timestamps and their value in seconds."""
    results: list[tuple[str, float]] = []
    for match in TIMESTAMP_PATTERN.finditer(text):
        h_str, m_str, s_str = match.group(1), match.group(2), match.group(3)
        hours = int(h_str) if h_str is not None else 0
        minutes = int(m_str)
        secs = int(s_str)
        if minutes >= 60 and h_str is not None:
            continue
        if secs >= 60:
            continue
        results.append((match.group(0), hours * 3600 + minutes * 60 + secs))
    return results


def compute_verdict(problems: ProblemsModel) -> str:
    """Compute exact programmatic verdict per guide Section 3."""
    yes_labels = [label for label, item in problems.ordered_items() if item.value == "yes"]
    if not yes_labels:
        return "Accepted"
    return "Problem: " + ", ".join(yes_labels)


def compute_review_status(clip: ClipReport, cfg: ProjectConfig) -> str:
    """Compute REVIEW STATUS without mutating the binary Verdict."""
    hold_reasons: list[str] = []
    if clip.expected_language.strip().lower() == "unconfirmed":
        hold_reasons.append("expected language unconfirmed")
    elif clip.language_basis == "provisional_inference":
        hold_reasons.append("expected language inferred provisionally")
    if clip.detected_language and "uncertain" in clip.detected_language.lower():
        hold_reasons.append("detected language uncertain")
    for label, item in clip.problems.ordered_items():
        if item.uncertain:
            hold_reasons.append(f"unresolved {label}")
    if clip.confidence == "low":
        hold_reasons.append("low confidence")
    if clip.check_items:
        for item in clip.check_items:
            low = item.lower()
            if any(
                kw in low
                for kw in (
                    "unresolved",
                    "unconfirmed",
                    "conflict",
                    "uncertain",
                    "missing",
                    "not configured",
                    "requires explicit",
                    "confirm",
                    "language lead",
                    "((",
                    "<inaudible>",
                )
            ):
                hold_reasons.append("CHECK items require review")
                break
    # Deduplicate preserving order
    seen: set[str] = set()
    unique = [r for r in hold_reasons if not (r in seen or seen.add(r))]
    if unique:
        return "Hold for review: " + "; ".join(unique)
    return "Ready for human sign-off"


def _format_checklist_item(label: str, item: ChecklistItem) -> str:
    if item.value == "no":
        return f"{label}: no"
    ev = (item.evidence or "").strip()
    if ev:
        return f"{label}: yes – {ev}"
    ts = ", ".join(item.timestamps)
    return f"{label}: yes – ({ts})" if ts else f"{label}: yes"


def format_clip_report_text(clip: ClipReport) -> str:
    """Format one clip report strictly matching guide Section 8."""
    if clip.status == "audio_not_verified" or not clip.audio_verified:
        reason = clip.failure_reason or "actual audio content could not be verified"
        return f"### {clip.original_filename}\nAUDIO NOT VERIFIED – {reason}"
    if clip.status == "failed":
        reason = clip.failure_reason or "processing failed"
        return f"### {clip.original_filename}\nNOT TRANSCRIBED – {reason}"

    dur = clip.duration_display or (
        clip.audio_stats.duration_formatted if clip.audio_stats else "00:00"
    )
    problems_line = " | ".join(
        _format_checklist_item(label, item) for label, item in clip.problems.ordered_items()
    )
    verdict = clip.verdict or compute_verdict(clip.problems)
    notes_line = " | ".join(
        _format_checklist_item(label, item) for label, item in clip.notes.ordered_items()
    )
    flags_line = " | ".join(
        _format_checklist_item(label, item) for label, item in clip.flags.ordered_items()
    )
    hes_line = str(clip.hesitations_found)
    if clip.hesitations_explanation:
        hes_line = f"{clip.hesitations_found}; {clip.hesitations_explanation}"
    read_line = clip.reading_suspected
    if clip.reading_suspected == "yes" and clip.reading_reasons:
        read_line = f"yes; {clip.reading_reasons}"
    check_line = "; ".join(clip.check_items) if clip.check_items else "none"

    return "\n".join(
        [
            f"### {clip.original_filename} – {dur} – speaker: {clip.speaker}",
            (
                f"LANGUAGE: Expected: {clip.expected_language} | "
                f"Basis: {clip.language_basis.replace('_', ' ')} | "
                f"Detected: {clip.detected_language or 'uncertain'}"
            ),
            "TRANSCRIPTION:",
            clip.transcription or "",
            f"PROBLEMS: {problems_line}",
            f"VERDICT: {verdict}",
            f"NOTES: {notes_line}",
            f"FLAGS: {flags_line}",
            f"HESITATIONS FOUND: {hes_line}",
            f"READING SUSPECTED: {read_line}",
            f"CONFIDENCE: {clip.confidence}",
            f"CHECK: {check_line}",
            f"REVIEW STATUS: {clip.review_status}",
        ]
    )


def count_transcript_hesitations(
    transcript: str, fillers_inventory: list[str] | None = None
) -> int:
    """Count bracketed hesitation tokens in transcript."""
    tokens = BRACKET_TOKEN_PATTERN.findall(transcript)
    if fillers_inventory:
        allowed = {f.strip().strip("[]").lower() for f in fillers_inventory if f.strip()}
        return sum(1 for t in tokens if t.strip().lower() in allowed)
    return len(tokens)


def _check_balanced_braces(text: str) -> list[str]:
    errors: list[str] = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
            if depth > 1:
                errors.append("Nested code-switch curly braces '{' are not allowed.")
                break
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errors.append("Unmatched closing '}' in transcription.")
                break
    if depth != 0:
        errors.append("Unclosed code-switch '{' in transcription.")
    return errors


def _check_tags_and_noise(text: str) -> list[str]:
    errors: list[str] = []
    noise_open = 0
    for match in TAG_PATTERN.finditer(text):
        tag = match.group(0)
        if tag == "<noise>":
            noise_open += 1
            if noise_open > 1:
                errors.append("Nested <noise> tag in transcription.")
        elif tag == "</noise>":
            noise_open -= 1
            if noise_open < 0:
                errors.append("Unmatched </noise> tag in transcription.")
        elif tag not in ALLOWED_STANDALONE_TAGS:
            errors.append(f"Disallowed inline tag in transcription: {tag}")
    if noise_open != 0:
        errors.append("Unclosed <noise> tag in transcription.")
    return errors


def validate_clip_report(clip: ClipReport, cfg: ProjectConfig) -> list[str]:
    """Run strict programmatic validation on a ClipReport."""
    errors: list[str] = []

    if clip.status in ("failed", "audio_not_verified"):
        if not clip.failure_reason or not clip.failure_reason.strip():
            errors.append("Failed/unverified clip must include a specific failure_reason.")
        if clip.transcription:
            errors.append("Failed/unverified clip must not contain a fabricated transcription.")
        return errors

    if not clip.audio_verified:
        errors.append("Completed clip must have audio_verified=True from actual audio listening.")

    if cfg.require_two_pass_audit:
        if not clip.pass1_completed or not clip.pass1_read_file_calls:
            errors.append("Two-pass enforcement: Pass 1 native audio listening provenance missing.")
        if not clip.pass2_audit_completed or not clip.pass2_read_file_calls:
            errors.append("Two-pass enforcement: Pass 2 blind independent audit provenance missing.")

    if clip.problems.distorted.value == "yes":
        ev_low = (clip.problems.distorted.evidence or "").lower()
        if "low rms" in ev_low and not any(
            kw in ev_low
            for kw in ("clip", "crackl", "dropout", "echo", "robotic", "compress", "unintelligible", "degrad", "difficult to hear")
        ):
            errors.append("Distorted: yes cannot rely on low RMS alone without degraded quality/intelligibility.")

    if clip.status != "completed":
        errors.append(f"Clip status must be completed or failed, got {clip.status}")
        return errors

    if not clip.audio_stats or not clip.audio_stats.decodable:
        errors.append("Completed clip requires verified decodable audio_stats.")

    if clip.transcription is None:
        errors.append("Completed clip missing transcription.")
    else:
        t = clip.transcription
        if "..." in t:
            errors.append("Three periods '...' found in transcription; use U+2026 if warranted.")
        if cfg.workflow == "core":
            for marked_tag in ("<noise>", "</noise>", "<chatter>"):
                if marked_tag in t:
                    errors.append(
                        f"Tag '{marked_tag}' is only allowed in marked_speech workflow, not core."
                    )
        em_positions = [i for i, ch in enumerate(t) if ch == "\u2014"]
        if em_positions:
            # Em dash only allowed at very end of transcript immediately after fragment
            if len(em_positions) > 1 or em_positions[0] != len(t.rstrip()) - 1:
                errors.append("Em dash U+2014 is only permitted at audio file end mid-word.")
        errors.extend(_check_balanced_braces(t))
        errors.extend(_check_tags_and_noise(t))

        # Hesitation count consistency
        if cfg.fillers_inventory:
            counted = count_transcript_hesitations(t, cfg.fillers_inventory)
            if clip.hesitations_found != counted:
                errors.append(
                    f"HESITATIONS FOUND ({clip.hesitations_found}) does not match "
                    f"approved inventory count in transcript ({counted})."
                )
        else:
            counted_all = count_transcript_hesitations(t, None)
            if clip.hesitations_found != counted_all:
                errors.append(
                    f"HESITATIONS FOUND ({clip.hesitations_found}) does not match "
                    f"bracketed hesitation count in transcript ({counted_all})."
                )

    if clip.audio_stats and clip.audio_stats.duration_seconds > 60.0:
        if clip.hesitations_found <= 1 and not (
            clip.hesitations_explanation and clip.hesitations_explanation.strip()
        ):
            errors.append(
                "Clip >60s with 0 or 1 hesitation requires explanation in HESITATIONS FOUND."
            )

    expected_verdict = compute_verdict(clip.problems)
    if clip.verdict != expected_verdict:
        errors.append(f"VERDICT '{clip.verdict}' != expected '{expected_verdict}'.")

    if clip.confidence not in CONFIDENCE_LEVELS:
        errors.append(f"Invalid confidence: {clip.confidence}")

    if clip.reading_suspected == "yes" and not (
        clip.reading_reasons and clip.reading_reasons.strip()
    ):
        errors.append("READING SUSPECTED is yes without supporting reasons.")

    # Evidence and timestamp bounds validation
    max_sec = clip.audio_stats.duration_seconds if clip.audio_stats else None
    all_groups = (
        clip.problems.ordered_items()
        + clip.notes.ordered_items()
        + clip.flags.ordered_items()
    )
    for label, item in all_groups:
        if item.value == "yes":
            ev = item.evidence or ""
            ts_list = extract_timestamps_seconds(ev)
            if not ev.strip():
                errors.append(f"{label}: yes requires non-empty evidence.")
            if not ts_list and not item.timestamps:
                errors.append(f"{label}: yes requires timestamped evidence.")
            if max_sec is not None:
                for raw_ts, sec in ts_list:
                    if sec > max_sec + 1.0:
                        errors.append(
                            f"{label} timestamp {raw_ts} ({sec}s) exceeds clip duration ({max_sec:.2f}s)."
                        )
                for raw_ts in item.timestamps:
                    for _, sec in extract_timestamps_seconds(raw_ts):
                        if sec > max_sec + 1.0:
                            errors.append(
                                f"{label} timestamp {raw_ts} ({sec}s) exceeds clip duration ({max_sec:.2f}s)."
                            )

    if clip.notes.noise.value == "yes":
        if not clip.notes.noise.subtypes:
            errors.append("Noise: yes requires at least one allowed subtype.")
        for st in clip.notes.noise.subtypes:
            if st not in NOISE_SUBTYPES:
                errors.append(f"Invalid Noise subtype: {st}")

    if max_sec is not None:
        for c_item in clip.check_items:
            for raw_ts, sec in extract_timestamps_seconds(c_item):
                if sec > max_sec + 1.0:
                    errors.append(
                        f"CHECK timestamp {raw_ts} ({sec}s) exceeds clip duration ({max_sec:.2f}s)."
                    )

    # Language settings consistency
    if clip.expected_language != cfg.expected_language:
        errors.append(
            f"Clip expected_language '{clip.expected_language}' differs from batch setting '{cfg.expected_language}'."
        )
    if clip.problems.wrong_language.value == "yes":
        if not clip.transcription or not clip.transcription.strip():
            if clip.problems.unintelligible.value != "yes":
                errors.append("Wrong-language recoverable clip must retain actual spoken transcription.")

    # Unresolved problem, unconfirmed/provisional expected language, or missing profile settings must be held
    has_unresolved_problem = any(item.uncertain for _, item in clip.problems.ordered_items())
    if (
        has_unresolved_problem
        or clip.expected_language.lower() == "unconfirmed"
        or clip.language_basis == "provisional_inference"
    ) and not (
        clip.review_status.startswith("Hold for review:")
    ):
        errors.append(
            "Unresolved Problem or unconfirmed expected language must set REVIEW STATUS to Hold for review."
        )

    return errors
