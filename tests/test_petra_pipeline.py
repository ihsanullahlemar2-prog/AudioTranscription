"""Synthetic unit and integration tests for PETRa pipeline."""

from __future__ import annotations

import zipfile
from pathlib import Path

import docx
import numpy as np
import pytest
import soundfile as sf

from petra.audio_analysis import analyze_audio_file
from petra.checkpoints import BatchManifest, CheckpointStore
from petra.config import ProjectConfig, config_fingerprint, load_config, save_language_profile, switch_language_isolated
from petra.docx_export import export_combined_docx, update_master_combined_docx
from petra.downloader import extract_drive_folder_ids, mark_content_duplicates
from petra.downloader import BatchDiscovery
from petra.guide import PROBLEM_LABELS, extract_guide
from petra.inference import (
    NativeAudioEvaluation,
    build_report_from_native_eval,
    check_native_backend_ready,
)
from petra.config import load_config
from petra.schema import (
    AudioStats,
    ChecklistItem,
    ClipManifestEntry,
    ClipReport,
    FlagsModel,
    NoiseFinding,
    NotesModel,
    ProblemsModel,
    compute_review_status,
    compute_verdict,
    format_clip_report_text,
    validate_clip_report,
)


def _make_speech_like_signal(duration_sec: float, sr: int = 16000) -> np.ndarray:
    """Synthesize speech-band modulated audio (300-2400 Hz) so spectral VAD detects speech."""
    t = np.linspace(0.0, duration_sec, int(duration_sec * sr), endpoint=False)
    env = 0.5 * (1.0 + np.sin(2.0 * np.pi * 3.5 * t))
    sig = (
        0.25 * np.sin(2.0 * np.pi * 420.0 * t)
        + 0.18 * np.sin(2.0 * np.pi * 980.0 * t)
        + 0.10 * np.sin(2.0 * np.pi * 1850.0 * t)
    )
    return (env * sig).astype(np.float32)


def _dummy_stats(duration_sec: float = 20.0) -> AudioStats:
    return AudioStats(
        duration_seconds=duration_sec,
        duration_formatted=f"00:{int(duration_sec):02d}",
        sample_rate=16000,
        channels=1,
        codec="opus",
        decodable=True,
        peak_dbfs=-3.0,
        rms_dbfs=-18.0,
        clipping_ratio=0.0,
        leading_silence_sec=0.2,
        trailing_silence_sec=0.2,
        max_speech_free_gap_sec=0.5,
    )


def test_guide_extraction_and_labels(tmp_path: Path) -> None:
    guide_docx = Path("PETRa_Multilingual_Guide_v2.docx")
    assert guide_docx.exists()
    bundle = extract_guide(
        docx_path=guide_docx,
        output_txt=tmp_path / "guide.txt",
        output_meta=tmp_path / "meta.json",
        write_files=True,
    )
    assert len(bundle.docx_sha256) == 64
    assert bundle.paragraph_count >= 190
    assert list(PROBLEM_LABELS) == [
        "Unintelligible",
        "Music",
        "Audible speech",
        "Silence over 10 s",
        "Not one take",
        "Distorted",
        "Wrong language",
        "Too short",
    ]


def test_url_extraction_preserves_order_and_dedups() -> None:
    raw = (
        "Batch 1: https://drive.google.com/drive/folders/1cZnxDPVlt9kRvP1GFD9IvpHUuH607vK4?usp=drive_link; "
        "Batch 2: https://drive.google.com/drive/folders/1vs3fdpPvNJ2YcW95G9tGkmo5KLOkMolj?usp=drive_link "
        "Duplicate: https://drive.google.com/drive/folders/1cZnxDPVlt9kRvP1GFD9IvpHUuH607vK4"
    )
    parsed = extract_drive_folder_ids(raw)
    assert [fid for fid, _ in parsed] == [
        "1cZnxDPVlt9kRvP1GFD9IvpHUuH607vK4",
        "1vs3fdpPvNJ2YcW95G9tGkmo5KLOkMolj",
    ]


def test_vad_5s_and_10s_boundaries_with_background_noise(tmp_path: Path) -> None:
    sr = 16000
    # 2s speech, 6.5s low flat white/machine noise (Pause > 5s), 2s speech, 11.5s low noise (Silence > 10s), 1.5s speech
    rng = np.random.default_rng(42)
    noise_6_5 = (0.008 * rng.standard_normal(int(6.5 * sr))).astype(np.float32)
    noise_11_5 = (0.008 * rng.standard_normal(int(11.5 * sr))).astype(np.float32)
    s1 = _make_speech_like_signal(2.0, sr)
    s2 = _make_speech_like_signal(2.0, sr)
    s3 = _make_speech_like_signal(1.5, sr)

    audio = np.concatenate([s1, noise_6_5, s2, noise_11_5, s3])
    wav_path = tmp_path / "boundary_test.wav"
    sf.write(str(wav_path), audio, sr)

    stats = analyze_audio_file(wav_path)
    assert stats.decodable is True
    assert 23.0 <= stats.duration_seconds <= 24.0
    assert len(stats.speech_free_gaps_gt_5s) == 1
    assert 5.5 <= (stats.speech_free_gaps_gt_5s[0][1] - stats.speech_free_gaps_gt_5s[0][0]) <= 7.5
    assert len(stats.speech_free_gaps_gt_10s) == 1
    assert 10.5 <= (stats.speech_free_gaps_gt_10s[0][1] - stats.speech_free_gaps_gt_10s[0][0]) <= 12.5


def test_verdict_wrong_language_and_validation() -> None:
    cfg = ProjectConfig(
        expected_language="Vietnamese",
        language_basis="user_instruction",
        fillers_inventory=["[ờ]", "[à]"],
    )
    probs = ProblemsModel(
        wrong_language=ChecklistItem(
            value="yes",
            evidence="Mandarin Chinese spoken throughout (00:00–00:15)",
            timestamps=["00:00–00:15"],
        ),
        music=ChecklistItem(
            value="yes",
            evidence="Radio music audible (00:04–00:09)",
            timestamps=["00:04–00:09"],
        ),
    )
    verdict = compute_verdict(probs)
    assert verdict == "Problem: Music, Wrong language"

    clip = ClipReport(
        source_id="id1",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=1,
        original_filename="20424.ogg",
        guide_sha256="a" * 64,
        guide_version="v2",
        model="agy-native",
        config_fingerprint="b" * 64,
        status="completed",
        audio_verified=True,
        pass1_completed=True,
        pass2_audit_completed=True,
        pass1_read_file_calls=["input/20424.ogg"],
        pass2_read_file_calls=["input/20424.ogg"],
        audio_stats=_dummy_stats(20.0),
        duration_display="00:20",
        expected_language="Vietnamese",
        language_basis="user_instruction",
        detected_language="Mandarin Chinese",
        transcription="[ờ] 你好，今天天气很好。",
        problems=probs,
        verdict=verdict,
        hesitations_found=1,
        confidence="high",
    )
    clip.review_status = compute_review_status(clip, cfg)
    assert validate_clip_report(clip, cfg) == []

    # Invalid timestamp exceeding clip duration (00:45 > 20s)
    bad_ts = clip.model_copy(deep=True)
    bad_ts.problems.music.evidence = "Radio music (00:45)"
    bad_ts.problems.music.timestamps = ["00:45"]
    errs = validate_clip_report(bad_ts, cfg)
    assert any("exceeds clip duration" in e for e in errs)

    # Disallowed three periods & unbalanced noise tag & wrong hesitation count
    bad_text = clip.model_copy(deep=True)
    bad_text.transcription = "你好... <noise>坏掉"
    bad_text.hesitations_found = 2
    errs2 = validate_clip_report(bad_text, cfg)
    assert any("Three periods" in e for e in errs2)
    assert any("Unclosed <noise>" in e for e in errs2)
    assert any("HESITATIONS FOUND" in e for e in errs2)

    # Failure report validation
    fail_clip = ClipReport(
        source_id="id_fail",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=2,
        original_filename="corrupt.ogg",
        guide_sha256="a" * 64,
        guide_version="v2",
        model="gemini-2.5-flash",
        config_fingerprint="b" * 64,
        status="failed",
        failure_reason="Corrupt header: could not decode audio stream",
    )
    assert validate_clip_report(fail_clip, cfg) == []
    txt = format_clip_report_text(fail_clip)
    assert txt == "### corrupt.ogg\nNOT TRANSCRIBED – Corrupt header: could not decode audio stream"


def test_duplicate_sha256_and_checkpoint_cache(tmp_path: Path) -> None:
    cfg = ProjectConfig(expected_language="Somali", language_basis="metadata")
    fp1 = config_fingerprint(cfg, "guidehash1")
    cfg_changed = ProjectConfig(expected_language="Khmer", language_basis="metadata")
    fp2 = config_fingerprint(cfg_changed, "guidehash1")
    assert fp1 != fp2

    store = CheckpointStore(tmp_path / "ckpt", tmp_path / "logs", "run_test")
    rep = ClipReport(
        source_id="srcA",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=1,
        original_filename="clip_a.ogg",
        sha256="deadbeef" * 8,
        guide_sha256="guidehash1",
        guide_version="v2",
        model=cfg.model,
        config_fingerprint=fp1,
        status="completed",
        audio_stats=_dummy_stats(12.0),
        expected_language="Somali",
        language_basis="metadata",
        detected_language="Somali",
        transcription="Salaan wanaagsan.",
        verdict="Accepted",
        review_status="Ready for human sign-off",
    )
    store.save_clip(rep)

    # Matching SHA-256 + fingerprint hits cache; different fingerprint misses
    assert store.load_cached_by_sha256("deadbeef" * 8, fp1, "guidehash1", cfg.model) is not None
    assert store.load_cached_by_sha256("deadbeef" * 8, fp2, "guidehash1", cfg.model) is None

    # Mark duplicates across batches without omitting any entry
    b1 = BatchDiscovery(
        batch_order=1,
        batch_id="b1",
        batch_name="batch 1",
        source_url="u1",
        entries=[
            ClipManifestEntry(
                source_id="srcA",
                batch_name="batch 1",
                batch_id="b1",
                batch_order=1,
                discovery_order=1,
                original_filename="clip_a.ogg",
                relative_path="clip_a.ogg",
                sha256="deadbeef" * 8,
            )
        ],
    )
    b2 = BatchDiscovery(
        batch_order=2,
        batch_id="b2",
        batch_name="batch 2",
        source_url="u2",
        entries=[
            ClipManifestEntry(
                source_id="srcB",
                batch_name="batch 2",
                batch_id="b2",
                batch_order=2,
                discovery_order=1,
                original_filename="renamed_copy.ogg",
                relative_path="renamed_copy.ogg",
                sha256="deadbeef" * 8,
            )
        ],
    )
    dups = mark_content_duplicates([b1, b2])
    assert dups == {"srcB": "srcA"}
    assert b2.entries[0].duplicate_of_source_id == "srcA"


def test_docx_export_multibatch_rtl_and_counts(tmp_path: Path) -> None:
    b1 = BatchManifest(
        batch_order=1,
        batch_id="b1",
        batch_name="batch 1",
        source_url="u1",
        enumeration_complete=True,
        order_basis="natural_filename_fallback",
        entries=[
            ClipManifestEntry(
                source_id="s1",
                batch_name="batch 1",
                batch_id="b1",
                batch_order=1,
                discovery_order=1,
                original_filename="pashto_01.ogg",
                relative_path="pashto_01.ogg",
            ),
            ClipManifestEntry(
                source_id="s2",
                batch_name="batch 1",
                batch_id="b1",
                batch_order=1,
                discovery_order=2,
                original_filename="broken_02.ogg",
                relative_path="broken_02.ogg",
            ),
        ],
    )
    b2 = BatchManifest(
        batch_order=2,
        batch_id="b2",
        batch_name="batch 2",
        source_url="u2",
        enumeration_complete=True,
        order_basis="natural_filename_fallback",
        entries=[
            ClipManifestEntry(
                source_id="s3",
                batch_name="batch 2",
                batch_id="b2",
                batch_order=2,
                discovery_order=1,
                original_filename="viet_03.ogg",
                relative_path="viet_03.ogg",
            )
        ],
    )

    rep1 = ClipReport(
        source_id="s1",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=1,
        original_filename="pashto_01.ogg",
        guide_sha256="g",
        guide_version="v2",
        model="gemini-2.5-flash",
        config_fingerprint="f",
        status="completed",
        audio_stats=_dummy_stats(15.0),
        duration_display="00:15",
        expected_language="Pashto",
        language_basis="user_instruction",
        detected_language="Pashto",
        transcription="سلام وروره، ته څنګه یې؟",
        verdict="Accepted",
        notes=NotesModel(
            noise=NoiseFinding(
                value="yes",
                evidence="Machine: fan hum (00:00–00:15)",
                timestamps=["00:00–00:15"],
                subtypes=["Machine"],
            )
        ),
        flags=FlagsModel(),
        review_status="Ready for human sign-off",
    )
    rep2 = ClipReport(
        source_id="s2",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=2,
        original_filename="broken_02.ogg",
        guide_sha256="g",
        guide_version="v2",
        model="gemini-2.5-flash",
        config_fingerprint="f",
        status="failed",
        failure_reason="Download failed: 403",
    )
    rep3 = ClipReport(
        source_id="s3",
        batch_name="batch 2",
        batch_id="b2",
        batch_order=2,
        discovery_order=1,
        original_filename="viet_03.ogg",
        guide_sha256="g",
        guide_version="v2",
        model="gemini-2.5-flash",
        config_fingerprint="f",
        status="completed",
        audio_stats=_dummy_stats(10.0),
        duration_display="00:10",
        expected_language="Pashto",
        language_basis="user_instruction",
        detected_language="Vietnamese",
        transcription="Xin chào bạn, hôm nay trời đẹp lắm.",
        problems=ProblemsModel(
            wrong_language=ChecklistItem(
                value="yes",
                evidence="Vietnamese spoken (00:00–00:10)",
                timestamps=["00:00–00:10"],
            )
        ),
        verdict="Problem: Wrong language",
        review_status="Ready for human sign-off",
    )

    out_path = export_combined_docx(
        batches=[b1, b2],
        reports_by_key={
            (1, 1, "s1"): rep1,
            (1, 2, "s2"): rep2,
            (2, 1, "s3"): rep3,
        },
        expected_language="Pashto",
        run_id="testrun1",
        output_dir=tmp_path / "output",
    )
    assert out_path.exists()
    assert zipfile.is_zipfile(out_path)
    doc = docx.Document(str(out_path))
    texts = [p.text for p in doc.paragraphs if p.text.strip()]
    assert texts[-1] == "FILES RECEIVED: 3 | SECTIONS RETURNED: 3"
    assert any("سلام وروره" in t for t in texts)
    assert any("NOT TRANSCRIBED – Download failed: 403" in t for t in texts)


def test_native_agy_backend_and_audio_not_verified(tmp_path: Path) -> None:
    legacy_cfg = tmp_path / "legacy.json"
    legacy_cfg.write_text('{"expected_language": "Mandarin Chinese", "model": "gemini-2.5-flash", "concurrency": 2}', encoding="utf-8")
    cfg = load_config(legacy_cfg)
    assert cfg.inference_backend == "agy_native"
    assert cfg.model == "agy-native"
    assert check_native_backend_ready(cfg)["external_api_required"] == "false"

    guide = extract_guide(write_files=False)
    entry = ClipManifestEntry(
        source_id="id_unv",
        batch_name="batch 1",
        batch_id="b1",
        batch_order=1,
        discovery_order=1,
        original_filename="unreadable.ogg",
        relative_path="unreadable.ogg",
    )
    unv_eval = NativeAudioEvaluation(
        audio_verified=False,
        detected_language="unknown",
        transcription="",
        problems=ProblemsModel(),
        notes=NotesModel(),
        flags=FlagsModel(),
        hesitations_found=0,
        failure_reason="Audio format unreadable by native reader",
    )
    rep = build_report_from_native_eval(entry, _dummy_stats(12.0), unv_eval, guide, cfg, "fp")
    assert rep.status == "audio_not_verified"
    assert rep.audio_verified is False
    assert format_clip_report_text(rep) == "### unreadable.ogg\nAUDIO NOT VERIFIED – Audio format unreadable by native reader"
    assert validate_clip_report(rep, cfg) == []


def test_two_pass_enforcement_low_rms_guard_and_language_isolation(tmp_path: Path) -> None:
    cfg = ProjectConfig(
        expected_language="Mandarin Chinese",
        language_basis="user_instruction",
        script_standard="Simplified Chinese",
        fillers_inventory=["[嗯]", "[呃]"],
        profiles_dir=str(tmp_path / "profiles"),
        require_two_pass_audit=True,
    )
    save_language_profile(cfg)

    # Switching to Vietnamese must NOT leak Mandarin Simplified Chinese or Mandarin fillers
    viet_cfg = switch_language_isolated(cfg, "Vietnamese", "user_instruction")
    assert viet_cfg.expected_language == "Vietnamese"
    assert viet_cfg.script_standard is None
    assert viet_cfg.fillers_inventory == []

    # Switching back to Mandarin restores the saved Mandarin profile
    restored = switch_language_isolated(viet_cfg, "Mandarin Chinese", "user_instruction")
    assert restored.script_standard == "Simplified Chinese"
    assert restored.fillers_inventory == ["[嗯]", "[呃]"]

    # Two-pass audit enforcement rejects completed report lacking Pass 2 provenance
    incomplete = ClipReport(
        source_id="s1",
        batch_name="b1",
        batch_id="b1",
        batch_order=1,
        discovery_order=1,
        original_filename="clip.ogg",
        guide_sha256="a" * 64,
        guide_version="v2",
        model="agy-native",
        config_fingerprint="b" * 64,
        status="completed",
        audio_verified=True,
        pass1_completed=True,
        pass2_audit_completed=False,
        pass1_read_file_calls=["clip.ogg"],
        pass2_read_file_calls=[],
        audio_stats=_dummy_stats(10.0),
        expected_language="Mandarin Chinese",
        language_basis="user_instruction",
        detected_language="Mandarin Chinese",
        transcription="你好。",
        verdict="Accepted",
        review_status="Ready for human sign-off",
    )
    errs = validate_clip_report(incomplete, cfg)
    assert any("Pass 2 blind independent audit" in e for e in errs)

    # Low RMS alone is NOT Distortion
    bad_dist = incomplete.model_copy(
        update={
            "pass2_audit_completed": True,
            "pass2_read_file_calls": ["clip.ogg"],
            "problems": ProblemsModel(
                distorted=ChecklistItem(
                    value="yes",
                    evidence="Low RMS (-25.0 dBFS) (00:00–00:10)",
                    timestamps=["00:00–00:10"],
                )
            ),
            "verdict": "Problem: Distorted",
        }
    )
    errs_dist = validate_clip_report(bad_dist, cfg)
    assert any("cannot rely on low RMS alone" in e for e in errs_dist)


def test_master_combined_docx_cumulative_update(tmp_path: Path) -> None:
    master_docx = tmp_path / "PETRa_All_Batches_Combined.docx"

    def _mk_clip(bo: int, do: int, bname: str, fname: str, text: str) -> tuple[BatchManifest, ClipReport]:
        entry = ClipManifestEntry(
            source_id=f"s_{bo}_{do}",
            batch_name=bname,
            batch_id=f"id_{bo}",
            batch_order=bo,
            discovery_order=do,
            original_filename=fname,
            relative_path=fname,
        )
        rep = ClipReport(
            source_id=entry.source_id,
            batch_name=bname,
            batch_id=entry.batch_id,
            batch_order=bo,
            discovery_order=do,
            original_filename=fname,
            guide_sha256="a" * 64,
            guide_version="v2",
            model="agy-native",
            config_fingerprint="b" * 64,
            status="completed",
            audio_verified=True,
            pass1_completed=True,
            pass2_audit_completed=True,
            pass1_read_file_calls=[fname],
            pass2_read_file_calls=[fname],
            audio_stats=_dummy_stats(12.0),
            expected_language="Mandarin Chinese",
            language_basis="user_instruction",
            detected_language="Mandarin Chinese",
            transcription=text,
            verdict="Accepted",
            confidence="high",
            review_status="Ready for human sign-off",
        )
        bm = BatchManifest(
            batch_order=bo,
            batch_id=entry.batch_id,
            batch_name=bname,
            source_url="https://example.com",
            enumeration_complete=True,
            order_basis="drive_dom",
            entries=[entry],
        )
        return bm, rep

    bm1, rep1 = _mk_clip(1, 1, "batch 1", "001.ogg", "第一批内容。")
    update_master_combined_docx(
        master_docx,
        new_batches=[bm1],
        reports_by_key={(1, 1, rep1.source_id): rep1},
    )

    bm2, rep2 = _mk_clip(1, 1, "batch 2", "002.ogg", "第二批内容。")
    update_master_combined_docx(
        master_docx,
        new_batches=[bm2],
        reports_by_key={(1, 1, rep2.source_id): rep2},
    )

    # Re-updating batch 1 replaces cleanly in place instead of duplicating sections
    bm1_upd, rep1_upd = _mk_clip(1, 1, "batch 1", "001.ogg", "第一批更新内容。")
    update_master_combined_docx(
        master_docx,
        new_batches=[bm1_upd],
        reports_by_key={(1, 1, rep1_upd.source_id): rep1_upd},
    )

    doc = docx.Document(str(master_docx))
    headings = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    assert headings == ["batch 1", "batch 2"]
    assert sum(1 for p in paras if p.startswith("### ")) == 2
    assert "第一批更新内容。" in paras
    assert "第一批内容。" not in paras
    assert paras[-1] == "FILES RECEIVED: 2 | SECTIONS RETURNED: 2"
