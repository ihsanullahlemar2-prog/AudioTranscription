"""Project configuration management and language-profile gap checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

CONFIG_DEFAULT_PATH = Path("config/project.json")
CONFIG_EXAMPLE_PATH = Path("config/project.example.json")


class ProjectConfig(BaseModel):
    """Persisted PETRa batch configuration (exclusive native AGY audio backend)."""

    expected_language: str = "unconfirmed"
    language_basis: Literal[
        "user_instruction",
        "tool_selection",
        "metadata",
        "provisional_inference",
        "unconfirmed",
    ] = "unconfirmed"
    regional_variety: str | None = None
    project_session_code: str | None = None
    workflow: Literal["core", "marked_speech"] = "core"
    target_feature: str | None = None
    script_standard: str | None = None
    dictionary_authority: str | None = None
    fillers_inventory: list[str] = Field(default_factory=list)
    code_switch_policy: str | None = None
    numerals_symbols_policy: str | None = None
    additional_rules: str | None = None
    report_language: str = "English"
    inference_backend: Literal["agy_native"] = "agy_native"
    model: str = "agy-native"
    require_two_pass_audit: bool = True
    low_rms_trigger_dbfs: float = -24.0
    profiles_dir: str = "config/profiles"
    master_docx_path: str | None = "PETRa_All_Batches_Combined.docx"
    output_mode: Literal["CODESPACE", "GOOGLE_DRIVE", "BOTH"] = "CODESPACE"
    drive_output_folder: str | None = None
    max_retries: int = Field(default=3, ge=0, le=10)
    chunk_duration_seconds: int = Field(default=600, ge=60)
    chunk_overlap_seconds: int = Field(default=10, ge=2)


def load_config(path: Path = CONFIG_DEFAULT_PATH) -> ProjectConfig:
    """Load config from JSON path, ignoring legacy external-API fields if present."""
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        # Migrate legacy external-API config keys cleanly to exclusive agy_native
        data.pop("permitted_budget", None)
        data.pop("concurrency", None)
        data["inference_backend"] = "agy_native"
        if not data.get("model") or "gemini" in str(data.get("model", "")).lower():
            data["model"] = "agy-native"
        return ProjectConfig.model_validate(data)
    if CONFIG_EXAMPLE_PATH.exists():
        data = json.loads(CONFIG_EXAMPLE_PATH.read_text(encoding="utf-8"))
        return ProjectConfig.model_validate(data)
    return ProjectConfig()


def save_config(cfg: ProjectConfig, path: Path = CONFIG_DEFAULT_PATH) -> None:
    """Atomically persist ProjectConfig to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _lang_slug(language: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in language.strip().lower()).strip("_") or "unconfirmed"


def save_language_profile(cfg: ProjectConfig) -> Path | None:
    """Persist language-specific profile separately so settings never leak across languages."""
    if cfg.expected_language.strip().lower() in ("", "unconfirmed"):
        return None
    profiles_root = Path(cfg.profiles_dir)
    profiles_root.mkdir(parents=True, exist_ok=True)
    prof_path = profiles_root / f"{_lang_slug(cfg.expected_language)}.json"
    profile_data = {
        "expected_language": cfg.expected_language,
        "regional_variety": cfg.regional_variety,
        "project_session_code": cfg.project_session_code,
        "workflow": cfg.workflow,
        "target_feature": cfg.target_feature,
        "script_standard": cfg.script_standard,
        "dictionary_authority": cfg.dictionary_authority,
        "fillers_inventory": cfg.fillers_inventory,
        "code_switch_policy": cfg.code_switch_policy,
        "numerals_symbols_policy": cfg.numerals_symbols_policy,
        "additional_rules": cfg.additional_rules,
    }
    tmp = prof_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(profile_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(prof_path)
    return prof_path


def switch_language_isolated(cfg: ProjectConfig, new_language: str, basis: str) -> ProjectConfig:
    """Switch expected language cleanly, loading its own saved profile or resetting language fields."""
    if new_language.strip().lower() == cfg.expected_language.strip().lower():
        return cfg.model_copy(update={"language_basis": basis})

    prof_path = Path(cfg.profiles_dir) / f"{_lang_slug(new_language)}.json"
    base_updates: dict = {
        "expected_language": new_language,
        "language_basis": basis,
        "regional_variety": None,
        "project_session_code": None,
        "target_feature": None,
        "script_standard": None,
        "dictionary_authority": None,
        "fillers_inventory": [],
        "code_switch_policy": None,
        "numerals_symbols_policy": None,
        "additional_rules": None,
    }
    if prof_path.exists():
        saved = json.loads(prof_path.read_text(encoding="utf-8"))
        for k in (
            "regional_variety",
            "project_session_code",
            "workflow",
            "target_feature",
            "script_standard",
            "dictionary_authority",
            "fillers_inventory",
            "code_switch_policy",
            "numerals_symbols_policy",
            "additional_rules",
        ):
            if k in saved:
                base_updates[k] = saved[k]
    return cfg.model_copy(update=base_updates)


def config_fingerprint(cfg: ProjectConfig, guide_sha256: str) -> str:
    """Compute stable SHA-256 fingerprint for deduplication/checkpoint validity."""
    relevant = {
        "guide_sha256": guide_sha256,
        "expected_language": cfg.expected_language,
        "language_basis": cfg.language_basis,
        "regional_variety": cfg.regional_variety,
        "project_session_code": cfg.project_session_code,
        "workflow": cfg.workflow,
        "target_feature": cfg.target_feature,
        "script_standard": cfg.script_standard,
        "dictionary_authority": cfg.dictionary_authority,
        "fillers_inventory": cfg.fillers_inventory,
        "code_switch_policy": cfg.code_switch_policy,
        "numerals_symbols_policy": cfg.numerals_symbols_policy,
        "additional_rules": cfg.additional_rules,
        "report_language": cfg.report_language,
        "inference_backend": cfg.inference_backend,
        "model": cfg.model,
    }
    encoded = json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def missing_profile_settings(cfg: ProjectConfig) -> list[str]:
    """Identify missing or unconfirmed settings that must appear in CHECK."""
    gaps: list[str] = []
    lang = cfg.expected_language.strip().lower()
    if lang in ("", "unconfirmed"):
        gaps.append("Expected language is unconfirmed; language verdict requires human review")
    if cfg.workflow == "marked_speech" and not cfg.target_feature:
        gaps.append("Marked-speech target feature is unspecified")
    if not cfg.script_standard:
        gaps.append("Script and orthographic standard not configured")
    if not cfg.dictionary_authority:
        gaps.append("Dictionary or lexical authority not configured")
    if not cfg.fillers_inventory:
        gaps.append("Approved filler and interjection inventory not configured")
    if not cfg.code_switch_policy:
        gaps.append("Code-switch script/romanization policy not configured")
    if not cfg.numerals_symbols_policy:
        gaps.append("Number and symbol conventions not configured")

    if "mandarin" in lang or "chinese" in lang:
        if not cfg.script_standard or not any(
            k in cfg.script_standard.lower() for k in ("simplified", "traditional")
        ):
            gaps.append("Mandarin requires explicit Simplified or Traditional script setting")
    if "tajik" in lang and not cfg.script_standard:
        gaps.append("Tajik requires explicit script setting (e.g. Tajik Cyrillic)")
    return gaps


def format_profile_for_prompt(cfg: ProjectConfig) -> str:
    """Format batch settings matching the guide's configuration block."""
    fillers = ", ".join(cfg.fillers_inventory) if cfg.fillers_inventory else "UNSPECIFIED"
    return "\n".join(
        [
            f"Batch language: {cfg.expected_language}",
            f"Language basis: {cfg.language_basis}",
            f"Variety or region: {cfg.regional_variety or 'UNSPECIFIED'}",
            f"Project or session code: {cfg.project_session_code or 'UNSPECIFIED'}",
            f"Workflow: {cfg.workflow.upper().replace('_', ' ')}",
            f"Target feature for marked speech: {cfg.target_feature or 'UNSPECIFIED'}",
            f"Script and orthographic standard: {cfg.script_standard or 'UNSPECIFIED'}",
            f"Dictionary or lexical authority: {cfg.dictionary_authority or 'UNSPECIFIED'}",
            f"Filler and interjection inventory: {fillers}",
            f"Code-switch script or romanization: {cfg.code_switch_policy or 'UNSPECIFIED'}",
            f"Number and symbol conventions: {cfg.numerals_symbols_policy or 'UNSPECIFIED'}",
            f"Additional language rules and version: {cfg.additional_rules or 'NONE'}",
            f"Report language: {cfg.report_language}",
        ]
    )
