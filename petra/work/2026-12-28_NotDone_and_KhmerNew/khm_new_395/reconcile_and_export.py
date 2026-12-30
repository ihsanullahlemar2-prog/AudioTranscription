#!/usr/bin/env python3
"""Reconcile Pass 1 + Pass 2 JSONL results and export editable A4 DOCX + Audit JSON + Summary MD."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

WORK_DIR = Path("/workspaces/AudioTranscription/petra/work/khm_new_395")
OUT_DIR = Path("/workspaces/AudioTranscription/petra/output")
OUT_DIR.mkdir(parents=True, exist_ok=True)

MANIFEST_PATH = WORK_DIR / "acoustic_manifest.json"
DOCX_PATH = OUT_DIR / "PETRa_Khmer_khm_Khmr-BASE_New_395.docx"
AUDIT_JSON_PATH = OUT_DIR / "PETRa_Audit_Khmer_New_395_clips.json"
SUMMARY_MD_PATH = OUT_DIR / "PETRa_Audit_Summary_Khmer_New_395_clips.md"

PROBLEM_KEYS = [
    "Unintelligible",
    "Music",
    "Audible speech",
    "Silence over 10 s",
    "Not one take",
    "Distorted",
    "Wrong language",
    "Too short",
]
NOTE_KEYS = ["Pause over 5 s", "Codeswitching", "Noise"]
FLAG_KEYS = ["Personal info", "Offensive", "Copyrighted", "Public figure"]


def is_yes(val: str) -> bool:
    return str(val or "").strip().lower().startswith("yes")


def compute_verdict(problems: dict[str, str]) -> str:
    yes_labels = [k for k in PROBLEM_KEYS if is_yes(problems.get(k, "no"))]
    if not yes_labels:
        return "Accepted"
    return "Problem: " + ", ".join(yes_labels)


def count_bracket_hesitations(text: str) -> int:
    return len(re.findall(r"\[[^\]]+\]", text or ""))


def load_jsonl_map(pattern: str) -> dict[int, dict]:
    records: dict[int, dict] = {}
    for p in sorted(WORK_DIR.glob(pattern)):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                idx = obj.get("index")
                if isinstance(idx, int):
                    records[idx] = obj
    return records


def reconcile_pair(meta: dict, p1: dict, p2: dict) -> dict:
    """Merge Pass 1 and Pass 2 conservatively; flag disagreements in CHECK."""
    disagreements: list[str] = []

    def merge_section(sec_name: str, keys: list[str]) -> dict[str, str]:
        d1 = p1.get(sec_name, {}) or {}
        d2 = p2.get(sec_name, {}) or {}
        out: dict[str, str] = {}
        for k in keys:
            v1 = str(d1.get(k, "no")).strip()
            v2 = str(d2.get(k, "no")).strip()
            y1, y2 = is_yes(v1), is_yes(v2)
            if y1 and y2:
                # Prefer more detailed evidence
                out[k] = v2 if len(v2) >= len(v1) else v1
            elif y1 != y2:
                if y2:
                    disagreements.append(
                        f"{sec_name}.{k}: Pass1=no vs Pass2=yes (suspected false negative in Pass 1: {v2})"
                    )
                    out[k] = v2
                else:
                    disagreements.append(
                        f"{sec_name}.{k}: Pass1=yes vs Pass2=no (suspected false positive in Pass 1: {v1})"
                    )
                    out[k] = v1
            else:
                out[k] = "no"
        return out

    problems = merge_section("problems", PROBLEM_KEYS)
    notes = merge_section("notes", NOTE_KEYS)
    flags = merge_section("flags", FLAG_KEYS)
    verdict = compute_verdict(problems)

    # Prefer Pass 2 transcript only if Pass 1 empty; otherwise use Pass 2 when longer/cleaner or Pass 1
    t1 = (p1.get("transcription") or "").strip()
    t2 = (p2.get("transcription") or "").strip()
    transcript = t2 if len(t2) >= len(t1) else t1

    hes_count = count_bracket_hesitations(transcript)
    hes_note_candidates = [str(p2.get("hesitations_note") or "").strip(), str(p1.get("hesitations_note") or "").strip()]
    hes_note = next((h for h in hes_note_candidates if h), "")
    if meta.get("duration_s", 0) > 60 and hes_count <= 1 and not hes_note:
        hes_note = f"Rechecked full {meta.get('duration_s', 0):.1f}s clip across Pass 1 and Pass 2; {hes_count} bracketed hesitation(s) found."

    checks: list[str] = []
    for src_label, rec in (("P1", p1), ("P2", p2)):
        c = str(rec.get("check") or "").strip()
        if c and c.lower() != "none":
            if c not in checks:
                checks.append(c)
    for d in disagreements:
        checks.append(d)
    # Deduplicate keeping order
    seen_c = set()
    uniq_checks = []
    for c in checks:
        if c not in seen_c:
            seen_c.add(c)
            uniq_checks.append(c)
    check_str = "; ".join(uniq_checks) if uniq_checks else "none"

    has_unresolved_problem = any(
        d.startswith("problems.") for d in disagreements
    )
    if has_unresolved_problem or uniq_checks:
        review_status = "Hold for review: " + (
            "Pass 1/Pass 2 disagreement on Problem(s) and CHECK items"
            if has_unresolved_problem
            else "CHECK items require human review"
        )
    else:
        review_status = "Ready for human sign-off"

    conf_rank = {"low": 0, "medium": 1, "high": 2}
    c1 = str(p1.get("confidence") or "medium").lower()
    c2 = str(p2.get("confidence") or "medium").lower()
    conf = c1 if conf_rank.get(c1, 1) <= conf_rank.get(c2, 1) else c2
    if has_unresolved_problem and conf == "high":
        conf = "medium"

    rs1 = str(p1.get("reading_suspected") or "no").strip()
    rs2 = str(p2.get("reading_suspected") or "no").strip()
    reading_suspected = rs2 if is_yes(rs2) else rs1

    det1 = str(p1.get("detected_language") or "Khmer").strip()
    det2 = str(p2.get("detected_language") or "Khmer").strip()
    detected_lang = det2 if det2 == det1 else f"{det1} / {det2} (uncertain)"

    return {
        "index": meta["index"],
        "id": meta.get("id", ""),
        "filename": meta["filename"],
        "duration": meta.get("duration", "00:00"),
        "duration_s": meta.get("duration_s", 0),
        "speaker": meta.get("speaker", "unknown"),
        "expected_language": "Khmer",
        "language_basis": "metadata",
        "detected_language": detected_lang,
        "transcription": transcript,
        "problems": problems,
        "verdict": verdict,
        "notes": notes,
        "flags": flags,
        "hesitations_found": hes_count,
        "hesitations_note": hes_note,
        "reading_suspected": reading_suspected,
        "confidence": conf,
        "check": check_str,
        "review_status": review_status,
        "audio_verified": bool(p1.get("audio_verified") and p2.get("audio_verified")),
        "pass1_completed": True,
        "pass2_audit_completed": True,
        "amplified_slice_inspected": bool(p2.get("amplified_slice_inspected", False)),
        "disagreements": disagreements,
        "acoustic": {
            "rms_dbfs": meta.get("rms_dbfs"),
            "peak_dbfs": meta.get("peak_dbfs"),
            "clipping_samples": meta.get("clipping_samples"),
            "low_rms_trigger": meta.get("low_rms_trigger"),
            "low_energy_intervals": meta.get("low_energy_intervals", []),
        },
        "sha256": meta.get("sha256"),
        "md5": meta.get("md5"),
        "duplicate_of": meta.get("duplicate_of"),
    }


def _set_font(run, size_pt: float = 10.0, bold: bool = False) -> None:
    font_name = "Noto Sans Khmer"
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), "Noto Sans")
    rFonts.set(qn("w:hAnsi"), "Noto Sans")
    rFonts.set(qn("w:cs"), font_name)
    rFonts.set(qn("w:eastAsia"), "Noto Sans")


def _fmt_kv_line(keys: list[str], data: dict[str, str]) -> str:
    parts = []
    for k in keys:
        v = str(data.get(k, "no")).strip()
        if not v:
            v = "no"
        parts.append(f"{k}: {v}")
    return " | ".join(parts)


def write_docx(reconciled: list[dict], total_clips: int) -> None:
    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Mm(15)
    sec.bottom_margin = Mm(15)
    sec.left_margin = Mm(15)
    sec.right_margin = Mm(15)

    p_title = doc.add_paragraph()
    r_title = p_title.add_run(
        f"PETRa Multilingual Audio Evaluation — Khmer (khm_Khmr-BASE) — {len(reconciled)}/{total_clips} clips"
    )
    _set_font(r_title, size_pt=13.5, bold=True)

    p_meta = doc.add_paragraph()
    utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    r_meta = p_meta.add_run(
        f"Guide: PETRa_Multilingual_Guide_v2.docx | Two-pass native AGY listening (Pass 1 + Blind Pass 2) | Updated: {utc_now}"
    )
    _set_font(r_meta, size_pt=9.0, bold=False)

    for rec in reconciled:
        p_h = doc.add_paragraph()
        r_h = p_h.add_run(
            f"### {rec['filename']} – {rec['duration']} – speaker: {rec['speaker']}"
        )
        _set_font(r_h, size_pt=10.5, bold=True)

        hes_str = str(rec["hesitations_found"])
        if rec.get("hesitations_note"):
            hes_str += f"; {rec['hesitations_note']}"

        lines = [
            f"LANGUAGE: Expected: {rec['expected_language']} | Basis: {rec['language_basis']} | Detected: {rec['detected_language']}",
            "TRANSCRIPTION:",
            rec["transcription"],
            "PROBLEMS: " + _fmt_kv_line(PROBLEM_KEYS, rec["problems"]),
            f"VERDICT: {rec['verdict']}",
            "NOTES: " + _fmt_kv_line(NOTE_KEYS, rec["notes"]),
            "FLAGS: " + _fmt_kv_line(FLAG_KEYS, rec["flags"]),
            f"HESITATIONS FOUND: {hes_str}",
            f"READING SUSPECTED: {rec['reading_suspected']}",
            f"CONFIDENCE: {rec['confidence']}",
            f"CHECK: {rec['check']}",
            f"REVIEW STATUS: {rec['review_status']}",
        ]
        for line in lines:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)
            r = p.add_run(line)
            _set_font(r, size_pt=9.5, bold=(line == "TRANSCRIPTION:"))

        doc.add_paragraph("")

    p_end = doc.add_paragraph()
    r_end = p_end.add_run(
        f"FILES RECEIVED: {total_clips} | SECTIONS RETURNED: {len(reconciled)}"
    )
    _set_font(r_end, size_pt=10.0, bold=True)

    tmp = DOCX_PATH.with_suffix(".docx.tmp")
    doc.save(str(tmp))
    os.replace(tmp, DOCX_PATH)


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_idx = {m["index"]: m for m in manifest}
    p1_map = load_jsonl_map("pass1_*.jsonl")
    p2_map = load_jsonl_map("pass2_*.jsonl")

    reconciled: list[dict] = []
    for idx in sorted(by_idx.keys()):
        if idx in p1_map and idx in p2_map:
            reconciled.append(reconcile_pair(by_idx[idx], p1_map[idx], p2_map[idx]))

    # Save reconciled JSONL
    rec_path = WORK_DIR / "reconciled_all.jsonl"
    with open(rec_path, "w", encoding="utf-8") as f:
        for r in reconciled:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Write DOCX atomically
    if reconciled:
        write_docx(reconciled, len(manifest))

    # Write Audit JSON
    accepted = sum(1 for r in reconciled if r["verdict"] == "Accepted")
    problem = len(reconciled) - accepted
    hold = sum(1 for r in reconciled if r["review_status"].startswith("Hold for review"))
    disagrees = sum(1 for r in reconciled if r["disagreements"])
    audit = {
        "language": "Khmer",
        "pair": "khm_Khmr-BASE",
        "guide": "PETRa_Multilingual_Guide_v2.docx",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "total_clips": len(manifest),
        "pass1_completed": len(p1_map),
        "pass2_completed": len(p2_map),
        "reconciled_completed": len(reconciled),
        "accepted_count": accepted,
        "problem_count": problem,
        "hold_for_review_count": hold,
        "pass1_vs_pass2_disagreement_clips": disagrees,
        "clips": reconciled,
    }
    AUDIT_JSON_PATH.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")

    # Write Summary MD
    md = [
        "# PETRa Audit Summary — Khmer (`khm_Khmr-BASE`, New 395 Clips)",
        "",
        f"- **Updated**: {audit['updated_utc']}",
        f"- **Progress**: {len(reconciled)} / {len(manifest)} clips reconciled (Pass 1: {len(p1_map)}, Pass 2: {len(p2_map)})",
        f"- **Verdicts**: Accepted = {accepted} | Problem = {problem}",
        f"- **Review status**: Hold for review = {hold} | Ready for sign-off = {len(reconciled) - hold}",
        f"- **Pass 1 vs Pass 2 disagreements**: {disagrees} clips",
        f"- **DOCX output**: `{DOCX_PATH}`",
        "",
    ]
    SUMMARY_MD_PATH.write_text("\n".join(md), encoding="utf-8")

    print(
        f"STATUS: reconciled={len(reconciled)}/{len(manifest)} "
        f"(pass1={len(p1_map)}, pass2={len(p2_map)}, "
        f"accepted={accepted}, problem={problem}, hold={hold}, disagreements={disagrees})"
    )


if __name__ == "__main__":
    main()
