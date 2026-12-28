"""Atomic per-clip checkpoints, content deduplication cache, run manifest, and failure logs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from petra.schema import ClipManifestEntry, ClipReport


class BatchManifest(BaseModel):
    """Persisted discovery metadata for one input folder."""

    batch_order: int
    batch_id: str
    batch_name: str
    source_url: str
    enumeration_complete: bool
    enumeration_warning: str | None = None
    order_basis: str
    ignored_non_audio: list[str] = Field(default_factory=list)
    entries: list[ClipManifestEntry] = Field(default_factory=list)


class RunManifest(BaseModel):
    """Complete manifest for one pipeline execution."""

    run_id: str
    created_utc: str
    guide_sha256: str
    guide_version: str
    config_fingerprint: str
    batches: list[BatchManifest] = Field(default_factory=list)
    duplicates_map: dict[str, str] = Field(default_factory=dict)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


class CheckpointStore:
    """Manages atomic per-clip JSON checkpoints and SHA-256 deduplication cache."""

    def __init__(self, checkpoints_root: Path, logs_root: Path, run_id: str) -> None:
        self.checkpoints_root = checkpoints_root
        self.run_dir = checkpoints_root / run_id
        self.clips_dir = self.run_dir / "clips"
        self.cache_dir = checkpoints_root / "cache"
        self.logs_root = logs_root
        self.run_id = run_id

        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.logs_root.mkdir(parents=True, exist_ok=True)

    @property
    def manifest_path(self) -> Path:
        return self.run_dir / "manifest.json"

    def save_manifest(self, manifest: RunManifest) -> None:
        _atomic_write_text(self.manifest_path, manifest.model_dump_json(indent=2) + "\n")

    def load_manifest(self) -> RunManifest | None:
        if not self.manifest_path.exists():
            return None
        return RunManifest.model_validate_json(self.manifest_path.read_text(encoding="utf-8"))

    def clip_path(self, batch_order: int, discovery_order: int, source_id: str) -> Path:
        safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in source_id)
        return self.clips_dir / f"b{batch_order:02d}_c{discovery_order:04d}_{safe_id}.json"

    def save_clip(self, report: ClipReport) -> None:
        path = self.clip_path(report.batch_order, report.discovery_order, report.source_id)
        _atomic_write_text(path, report.model_dump_json(indent=2) + "\n")

        # Also update deduplication cache only for verified completed clips
        if report.status == "completed" and report.sha256:
            cache_file = self.cache_dir / f"{report.sha256}_{report.config_fingerprint}.json"
            _atomic_write_text(cache_file, report.model_dump_json(indent=2) + "\n")

    def load_clip(
        self, batch_order: int, discovery_order: int, source_id: str, config_fp: str
    ) -> ClipReport | None:
        path = self.clip_path(batch_order, discovery_order, source_id)
        if not path.exists():
            return None
        try:
            report = ClipReport.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if report.config_fingerprint != config_fp:
            return None
        return report

    def load_cached_by_sha256(
        self, sha256: str, config_fp: str, guide_sha256: str, model: str
    ) -> ClipReport | None:
        """Reuse verified evaluation only when content SHA-256, guide, config, and model match."""
        cache_file = self.cache_dir / f"{sha256}_{config_fp}.json"
        if not cache_file.exists():
            return None
        try:
            cached = ClipReport.model_validate_json(cache_file.read_text(encoding="utf-8"))
        except Exception:
            return None
        if (
            cached.status == "completed"
            and cached.sha256 == sha256
            and cached.config_fingerprint == config_fp
            and cached.guide_sha256 == guide_sha256
            and cached.model == model
        ):
            return cached
        return None

    def log_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Append structured operational log without transcripts or PII."""
        record = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "event": event_type,
            **payload,
        }
        log_file = self.logs_root / f"{self.run_id}.jsonl"
        with log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
