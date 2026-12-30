#!/usr/bin/env python3
"""Merge Pass 1 + Pass 2 JSONL shards for a to_post_edit language batch,
compare Pass 1 vs Pass 2 (suspected FP/FN logged in CHECK), validate,
and export Audit JSON, Audit Summary MD, and editable A4 DOCX."""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

PROB_KEYS = [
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


def is_yes(val) -> bool:
    if val is None:
        return False
    s = str(val).strip().lower()
    return s == "yes" or s.startswith("yes ") or s.startswith("yes–") or s.startswith("yes-") or s.startswith("yes(") or s.startswith("yes:")


def norm_probs(probs: dict, fallback_probs: dict | None = None) -> dict:
    out = {}
    for k in PROB_KEYS:
        if k in probs:
            out[k] = str(probs[k]).strip()
        elif fallback_probs and k in fallback_probs:
            out[k] = str(fallback_probs[k]).strip()
        else:
            out[k] = "no"
    # Map common legacy synonyms only when explicitly 'yes'
    if is_yes(probs.get("Not Pashto")) and not is_yes(out["Wrong language"]):
        out["Wrong language"] = str(probs["Not Pashto"]).strip()
    if is_yes(probs.get("Short")) and not is_yes(out["Too short"]):
        out["Too short"] = str(probs["Short"]).strip()
    if is_yes(probs.get("Multiple Speakers")) and not is_yes(out["Audible speech"]):
        out["Audible speech"] = str(probs["Multiple Speakers"]).strip()
    return out


def norm_notes(notes: dict, fallback_notes: dict | None = None) -> dict:
    out = {}
    for k in NOTE_KEYS:
        if k in notes:
            out[k] = str(notes[k]).strip()
        elif fallback_notes and k in fallback_notes:
            out[k] = str(fallback_notes[k]).strip()
        else:
            out[k] = "no"
    return out


def norm_flags(flags: dict, fallback_flags: dict | None = None) -> dict:
    out = {}
    for k in FLAG_KEYS:
        if k in flags:
            out[k] = str(flags[k]).strip()
        elif fallback_flags and k in fallback_flags:
            out[k] = str(fallback_flags[k]).strip()
        else:
            out[k] = "no"
    return out


def compute_verdict(probs: dict) -> str:
    yes_labels = [k for k in PROB_KEYS if is_yes(probs.get(k))]
    if not yes_labels:
        return "Accepted"
    return "Problem: " + ", ".join(yes_labels)


def load_shards(work_dir: Path, pattern: str) -> dict[int, dict]:
    items: dict[int, dict] = {}
    files = sorted(glob.glob(str(work_dir / pattern)))
    # Retry shards win over initial shards
    files.sort(key=lambda x: (1 if "retry" in os.path.basename(x) else 0, os.path.basename(x)))
    for fp in files:
        with open(fp, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                idx = int(obj["index"])
                if idx in items and items[idx].get("audio_verified") and not obj.get("audio_verified"):
                    continue
                items[idx] = obj
    return items


def set_rtl(paragraph) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    pPr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def write_docx(
    docx_path: Path,
    language: str,
    pair: str,
    clips: list[dict],
    rtl_transcript: bool = False,
) -> None:
    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(18)
        section.bottom_margin = Mm(18)
        section.left_margin = Mm(18)
        section.right_margin = Mm(18)

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    title = doc.add_heading(f"PETRa Multilingual Audio Evaluation — {language} ({pair})", level=0)
    title.runs[0].font.size = Pt(15)
    meta = doc.add_paragraph(
        f"Guide: PETRa_Multilingual_Guide_v2.docx | Batch: to_post_edit | "
        f"Total clips: {len(clips)} | "
        f"Accepted: {sum(1 for c in clips if c['verdict'] == 'Accepted')} | "
        f"Problem: {sum(1 for c in clips if c['verdict'] != 'Accepted')} | "
        f"Hold for review: {sum(1 for c in clips if str(c.get('review_status', '')).startswith('Hold'))}"
    )
    meta.runs[0].font.size = Pt(9.5)

    for c in clips:
        h = doc.add_heading(
            f"{c['filename']} – {c['duration']} – speaker: {c.get('speaker', 'unknown')}",
            level=3,
        )
        h.runs[0].font.size = Pt(10.5)

        p_lang = doc.add_paragraph(
            f"LANGUAGE: Expected: {c.get('expected_language', language)} | "
            f"Basis: {c.get('language_basis', 'metadata')} | "
            f"Detected: {c.get('detected_language', language)}"
        )
        p_lang.paragraph_format.space_after = Pt(2)

        p_tr_hdr = doc.add_paragraph("TRANSCRIPTION:")
        p_tr_hdr.runs[0].bold = True
        p_tr_hdr.paragraph_format.space_after = Pt(1)

        p_tr = doc.add_paragraph(str(c.get("transcription", "")))
        p_tr.paragraph_format.space_after = Pt(2)
        if rtl_transcript:
            set_rtl(p_tr)

        probs_str = " | ".join(f"{k}: {c['problems'].get(k, 'no')}" for k in PROB_KEYS)
        notes_str = " | ".join(f"{k}: {c['notes'].get(k, 'no')}" for k in NOTE_KEYS)
        flags_str = " | ".join(f"{k}: {c['flags'].get(k, 'no')}" for k in FLAG_KEYS)

        p_pr = doc.add_paragraph(f"PROBLEMS: {probs_str}")
        p_pr.paragraph_format.space_after = Pt(1)

        p_v = doc.add_paragraph(f"VERDICT: {c['verdict']}")
        p_v.runs[0].bold = True
        p_v.paragraph_format.space_after = Pt(1)

        p_n = doc.add_paragraph(f"NOTES: {notes_str}")
        p_n.paragraph_format.space_after = Pt(1)

        p_f = doc.add_paragraph(f"FLAGS: {flags_str}")
        p_f.paragraph_format.space_after = Pt(1)

        h_note = f"; {c['hesitations_note']}" if c.get("hesitations_note") else ""
        p_h = doc.add_paragraph(f"HESITATIONS FOUND: {c.get('hesitations_found', 0)}{h_note}")
        p_h.paragraph_format.space_after = Pt(1)

        p_r = doc.add_paragraph(f"READING SUSPECTED: {c.get('reading_suspected', 'no')}")
        p_r.paragraph_format.space_after = Pt(1)

        p_conf = doc.add_paragraph(f"CONFIDENCE: {c.get('confidence', 'medium')}")
        p_conf.paragraph_format.space_after = Pt(1)

        chk = str(c.get("check", "")).strip() or "none"
        p_chk = doc.add_paragraph(f"CHECK: {chk}")
        p_chk.paragraph_format.space_after = Pt(1)

        p_rs = doc.add_paragraph(f"REVIEW STATUS: {c.get('review_status', 'Ready for human sign-off')}")
        p_rs.paragraph_format.space_after = Pt(8)

    footer_p = doc.add_paragraph(
        f"FILES RECEIVED: {len(clips)} | SECTIONS RETURNED: {len(clips)}"
    )
    footer_p.runs[0].bold = True

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_path))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--language", required=True)
    ap.add_argument("--language-slug", required=True)
    ap.add_argument("--pair", required=True)
    ap.add_argument("--expected", type=int, required=True)
    ap.add_argument("--rtl", action="store_true")
    ap.add_argument("--pass1-only", action="store_true", help="Export using Pass 1 shards only (explicit user override of AGENTS.md two-pass rule)")
    ap.add_argument("--out-dir", default="/workspaces/AudioTranscription/petra/output")
    args = ap.parse_args()

    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)

    ac_list = json.loads((work_dir / "acoustic_stats.json").read_text(encoding="utf-8"))
    ac_by_idx = {int(x["index"]): x for x in ac_list}

    p1 = load_shards(work_dir, "pass1_shard_*.jsonl")
    p2 = {} if args.pass1_only else load_shards(work_dir, "pass2_shard_*.jsonl")

    missing_p1 = [i for i in range(1, args.expected + 1) if i not in p1]
    missing_p2 = [] if args.pass1_only else [i for i in range(1, args.expected + 1) if i not in p2]
    if missing_p1 or missing_p2:
        raise SystemExit(
            f"Incomplete shards! missing_p1={missing_p1[:20]} ({len(missing_p1)}), "
            f"missing_p2={missing_p2[:20]} ({len(missing_p2)})"
        )

    merged_clips = []
    disagree_clips = 0
    low_rms_count = sum(1 for x in ac_list if x.get("low_rms_trigger"))
    verdict_counts: Counter[str] = Counter()
    notes_counts: Counter[str] = Counter({k: 0 for k in NOTE_KEYS})
    clips_with_flags = 0
    hold_count = 0

    for idx in range(1, args.expected + 1):
        c1 = p1[idx]
        ac = ac_by_idx[idx]

        if args.pass1_only:
            final_probs = norm_probs(c1.get("problems", {}))
            final_notes = norm_notes(c1.get("notes", {}))
            final_flags = norm_flags(c1.get("flags", {}))
            for k in NOTE_KEYS:
                if is_yes(final_notes[k]):
                    notes_counts[k] += 1
            if any(is_yes(final_flags[k]) for k in FLAG_KEYS):
                clips_with_flags += 1

            verdict = compute_verdict(final_probs)
            verdict_counts[verdict] += 1

            chk = str(c1.get("check", "")).strip() or "none"
            base_rs = str(c1.get("review_status", "Ready for human sign-off")).strip()
            if any(is_yes(final_probs[k]) for k in PROB_KEYS) and not base_rs.startswith("Hold"):
                review_status = f"Hold for review: {verdict}"
            else:
                review_status = base_rs if base_rs == "Ready for human sign-off" or base_rs.startswith("Hold") else "Ready for human sign-off"
            if review_status.startswith("Hold"):
                hold_count += 1

            audio_verified = bool(c1.get("audio_verified"))
            merged_clips.append(
                {
                    "index": idx,
                    "filename": c1.get("filename") or ac["filename"],
                    "duration": c1.get("duration") or ac["duration"],
                    "speaker": c1.get("speaker") or ac.get("speaker", "unknown"),
                    "expected_language": c1.get("expected_language", args.language),
                    "language_basis": c1.get("language_basis", "metadata"),
                    "detected_language": c1.get("detected_language", args.language),
                    "transcription": c1.get("transcription", ""),
                    "problems": final_probs,
                    "verdict": verdict,
                    "notes": final_notes,
                    "flags": final_flags,
                    "hesitations_found": c1.get("hesitations_found", 0),
                    "hesitations_note": c1.get("hesitations_note", ""),
                    "reading_suspected": c1.get("reading_suspected", "no"),
                    "confidence": c1.get("confidence", "medium"),
                    "check": chk,
                    "review_status": review_status,
                    "pass1_completed": True,
                    "audio_verified": audio_verified,
                    "pass2_audit_completed": False,
                    "amplified_slice_inspected": bool(c1.get("amp_slice_checked") or c1.get("amplified_slice_inspected")),
                    "pass1_vs_pass2_disagreements": [],
                }
            )
            continue

        c2 = p2[idx]

        p1_probs = norm_probs(c1.get("problems", {}))
        p2_probs = norm_probs(c2.get("problems", {}), fallback_probs=None)
        p1_notes = norm_notes(c1.get("notes", {}))
        p2_notes = norm_notes(c2.get("notes", {}), fallback_notes=p1_notes)
        p1_flags = norm_flags(c1.get("flags", {}))
        p2_flags = norm_flags(c2.get("flags", {}), fallback_flags=p1_flags)

        disagreements = []
        final_probs = {}
        for k in PROB_KEYS:
            y1 = is_yes(p1_probs[k])
            y2 = is_yes(p2_probs[k])
            if y1 != y2:
                disagreements.append(
                    f"Problem '{k}': Pass 1={'yes' if y1 else 'no'} vs Pass 2={'yes' if y2 else 'no'} "
                    f"(suspected {'FP in Pass 1 / FN in Pass 2' if y1 else 'FN in Pass 1 / FP in Pass 2'})"
                )
                # Conservative: preserve positive finding for human review until resolved
                final_probs[k] = p1_probs[k] if y1 else p2_probs[k]
            else:
                final_probs[k] = p2_probs[k] if y2 else "no"

        for k in NOTE_KEYS:
            y1 = is_yes(p1_notes[k])
            y2 = is_yes(p2_notes[k])
            if y1 != y2:
                disagreements.append(
                    f"Note '{k}': Pass 1={'yes' if y1 else 'no'} vs Pass 2={'yes' if y2 else 'no'}"
                )

        final_notes = {}
        for k in NOTE_KEYS:
            y1 = is_yes(p1_notes[k])
            y2 = is_yes(p2_notes[k])
            if y2:
                final_notes[k] = p2_notes[k]
            elif y1:
                final_notes[k] = p1_notes[k]
            else:
                final_notes[k] = "no"
            if is_yes(final_notes[k]):
                notes_counts[k] += 1

        final_flags = {}
        has_flag = False
        for k in FLAG_KEYS:
            y1 = is_yes(p1_flags[k])
            y2 = is_yes(p2_flags[k])
            if y2:
                final_flags[k] = p2_flags[k]
            elif y1:
                final_flags[k] = p1_flags[k]
            else:
                final_flags[k] = "no"
            if is_yes(final_flags[k]):
                has_flag = True
        if has_flag:
            clips_with_flags += 1

        verdict = compute_verdict(final_probs)
        verdict_counts[verdict] += 1

        check_parts = []
        for s in (str(c2.get("check", "")).strip(), str(c1.get("check", "")).strip()):
            if s and s.lower() != "none" and s not in check_parts:
                check_parts.append(s)
        if disagreements:
            disagree_clips += 1
            check_parts.append("Pass 1 vs Pass 2: " + "; ".join(disagreements))
        check_str = " | ".join(check_parts) if check_parts else "none"

        base_rs = str(c2.get("review_status", "Ready for human sign-off")).strip()
        if disagreements or any(is_yes(final_probs[k]) for k in PROB_KEYS):
            review_status = (
                base_rs
                if base_rs.startswith("Hold")
                else "Hold for review: " + ("; ".join(disagreements) if disagreements else verdict)
            )
        else:
            review_status = base_rs if base_rs in ("Ready for human sign-off",) or base_rs.startswith("Hold") else "Ready for human sign-off"

        if review_status.startswith("Hold"):
            hold_count += 1

        audio_verified = bool(c1.get("audio_verified")) and bool(c2.get("audio_verified"))
        merged_clips.append(
            {
                "index": idx,
                "filename": c2.get("filename") or c1.get("filename") or ac["filename"],
                "duration": c2.get("duration") or c1.get("duration") or ac["duration"],
                "speaker": c2.get("speaker") or c1.get("speaker") or ac.get("speaker", "unknown"),
                "expected_language": c2.get("expected_language", args.language),
                "language_basis": c2.get("language_basis", "metadata"),
                "detected_language": c2.get("detected_language", args.language),
                "transcription": c2.get("transcription") or c1.get("transcription", ""),
                "problems": final_probs,
                "verdict": verdict,
                "notes": final_notes,
                "flags": final_flags,
                "hesitations_found": c2.get("hesitations_found", c1.get("hesitations_found", 0)),
                "hesitations_note": c2.get("hesitations_note", c1.get("hesitations_note", "")),
                "reading_suspected": c2.get("reading_suspected", c1.get("reading_suspected", "no")),
                "confidence": c2.get("confidence", c1.get("confidence", "medium")),
                "check": check_str,
                "review_status": review_status,
                "pass1_completed": True,
                "audio_verified": audio_verified,
                "pass2_audit_completed": True,
                "amplified_slice_inspected": bool(c2.get("amp_slice_checked") or c2.get("amplified_slice_inspected")),
                "pass1_vs_pass2_disagreements": disagreements,
            }
        )

    all_verified = all(c["audio_verified"] for c in merged_clips)
    accepted_count = verdict_counts.get("Accepted", 0)
    problem_count = len(merged_clips) - accepted_count

    audit_obj = {
        "batch": f"to_post_edit_{work_dir.name}",
        "language": args.language,
        "pair": args.pair,
        "guide": "PETRa_Multilingual_Guide_v2.docx",
        "workflow_mode": "pass1_only (explicit user override of AGENTS.md)" if args.pass1_only else "two_pass_blind_audit",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "total_clips": len(merged_clips),
        "pass1_completed": len(merged_clips),
        "pass2_completed": 0 if args.pass1_only else len(merged_clips),
        "all_audio_verified": all_verified,
        "verdict_counts": dict(verdict_counts),
        "accepted_count": accepted_count,
        "problem_count": problem_count,
        "notes_counts": dict(notes_counts),
        "clips_with_flags": clips_with_flags,
        "hold_for_review": hold_count,
        "pass1_vs_pass2_disagreements": disagree_clips,
        "clips": merged_clips,
    }

    json_path = out_dir / f"PETRa_Audit_{args.language_slug}_ToPostEdit_{args.expected}_clips.json"
    md_path = out_dir / f"PETRa_Audit_Summary_{args.language_slug}_ToPostEdit_{args.expected}_clips.md"
    docx_path = out_dir / f"PETRa_{args.language_slug}_{args.pair}_ToPostEdit_{args.expected}.docx"

    json_path.write_text(json.dumps(audit_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    pass_line = (
        f"- **Pass 1 Only (explicit user override of AGENTS.md):** **{len(merged_clips)} / {len(merged_clips)} completed** (`pass2_completed=0`, `all_audio_verified={all_verified}`)"
        if args.pass1_only
        else f"- **Pass 1 + Pass 2 Blind Audit:** **{len(merged_clips)} / {len(merged_clips)} completed** (`all_audio_verified={all_verified}`)"
    )
    disagree_line = (
        "- **Pass 1 vs Pass 2 disagreements:** N/A (Pass 1 only)"
        if args.pass1_only
        else f"- **Pass 1 vs Pass 2 disagreements:** {disagree_clips} clips (logged in `CHECK` + `Hold for review`)"
    )

    md_text = f"""# PETRa Audit Summary — {args.language} (`{args.pair}`, `to_post_edit`, {args.expected} Clips)

- **Guide:** `PETRa_Multilingual_Guide_v2.docx`
- **Files Received / Sections Returned:** **{len(merged_clips)} / {len(merged_clips)}**
{pass_line}
- **Verdicts:** {dict(verdict_counts)}
- **Accepted / Problem:** **{accepted_count} / {problem_count}**
- **Notes:** {dict(notes_counts)}
- **Clips with Flags:** {clips_with_flags}
- **Low-RMS Triggers (`<-24 dBFS`):** {low_rms_count} / {len(merged_clips)}
{disagree_line}
- **Hold for review:** {hold_count} / {len(merged_clips)}
- **DOCX Output:** `output/{docx_path.name}`
- **Audit JSON:** `output/{json_path.name}`
"""
    md_path.write_text(md_text, encoding="utf-8")

    write_docx(docx_path, args.language, args.pair, merged_clips, rtl_transcript=args.rtl)
    print(f"Exported OK:\n  {json_path}\n  {md_path}\n  {docx_path}")
    print(
        f"Summary: total={len(merged_clips)} all_verified={all_verified} "
        f"accepted={accepted_count} problem={problem_count} "
        f"disagree={disagree_clips} hold={hold_count}"
    )


if __name__ == "__main__":
    main()
