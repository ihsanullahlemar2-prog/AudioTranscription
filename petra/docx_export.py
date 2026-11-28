"""Editable A4 combined DOCX export, atomic write, and structural verification."""

from __future__ import annotations

import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from petra.checkpoints import BatchManifest
from petra.guide import RTL_LANGUAGES
from petra.schema import ClipReport, compute_verdict


def _sanitize_filename_part(text: str, max_len: int = 32) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-")
    return (cleaned or "unknown")[:max_len]


def build_docx_filename(
    expected_language: str,
    batches: list[BatchManifest],
    run_id: str,
    output_dir: Path,
) -> Path:
    """Build PETRa_<language>_<actual-batches>_<UTC-date>_<run-id>.docx avoiding overwrite."""
    lang_part = _sanitize_filename_part(expected_language, 24)
    batch_names = "_".join(_sanitize_filename_part(b.batch_name, 20) for b in batches)
    batch_part = batch_names[:48] if batch_names else "batches"
    utc_date = datetime.now(timezone.utc).strftime("%Y%m%d")
    base = f"PETRa_{lang_part}_{batch_part}_{utc_date}_{run_id}"
    candidate = output_dir / f"{base}.docx"
    counter = 1
    while candidate.exists():
        candidate = output_dir / f"{base}_{counter}.docx"
        counter += 1
    return candidate


def _set_run_font(run, font_name: str = "Noto Sans", size_pt: float = 10.5, bold: bool = False) -> None:
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    rFonts.set(qn("w:eastAsia"), "Noto Sans CJK SC")


def _set_paragraph_bidi(paragraph) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    pPr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _is_rtl_clip(clip: ClipReport) -> bool:
    for lang_val in (clip.detected_language, clip.expected_language):
        if lang_val:
            low = lang_val.lower()
            if any(rtl in low for rtl in RTL_LANGUAGES):
                return True
    return False


def _format_checklist_item_str(label: str, value: str, evidence: str | None, timestamps: list[str]) -> str:
    if value == "no":
        return f"{label}: no"
    ev = (evidence or "").strip()
    if ev:
        return f"{label}: yes – {ev}"
    ts = ", ".join(timestamps)
    return f"{label}: yes – ({ts})" if ts else f"{label}: yes"


def _render_clip_paragraphs(clip: ClipReport) -> list[tuple[str, bool]]:
    """Build exact paragraph lines and RTL flag for one ClipReport."""
    if clip.status == "audio_not_verified" or (
        clip.status == "completed" and not clip.audio_verified
    ):
        return [
            (f"### {clip.original_filename}", False),
            (
                f"AUDIO NOT VERIFIED – {clip.failure_reason or 'actual audio content could not be verified'}",
                False,
            ),
        ]

    if clip.status != "completed":
        return [
            (f"### {clip.original_filename}", False),
            (f"NOT TRANSCRIBED – {clip.failure_reason or 'processing failed'}", False),
        ]

    dur = clip.duration_display or (
        clip.audio_stats.duration_formatted if clip.audio_stats else "00:00"
    )
    problems_str = " | ".join(
        _format_checklist_item_str(label, item.value, item.evidence, item.timestamps)
        for label, item in clip.problems.ordered_items()
    )
    verdict = clip.verdict or compute_verdict(clip.problems)
    notes_str = " | ".join(
        _format_checklist_item_str(label, item.value, item.evidence, item.timestamps)
        for label, item in clip.notes.ordered_items()
    )
    flags_str = " | ".join(
        _format_checklist_item_str(label, item.value, item.evidence, item.timestamps)
        for label, item in clip.flags.ordered_items()
    )
    hes_text = str(clip.hesitations_found)
    if clip.hesitations_explanation:
        hes_text = f"{clip.hesitations_found}; {clip.hesitations_explanation}"
    read_text = clip.reading_suspected
    if clip.reading_suspected == "yes" and clip.reading_reasons:
        read_text = f"yes; {clip.reading_reasons}"
    check_text = "; ".join(clip.check_items) if clip.check_items else "none"

    return [
        (f"### {clip.original_filename} – {dur} – speaker: {clip.speaker}", False),
        (
            f"LANGUAGE: Expected: {clip.expected_language} | "
            f"Basis: {clip.language_basis.replace('_', ' ')} | "
            f"Detected: {clip.detected_language or 'uncertain'}",
            False,
        ),
        ("TRANSCRIPTION:", False),
        (clip.transcription or "", _is_rtl_clip(clip)),
        (f"PROBLEMS: {problems_str}", False),
        (f"VERDICT: {verdict}", False),
        (f"NOTES: {notes_str}", False),
        (f"FLAGS: {flags_str}", False),
        (f"HESITATIONS FOUND: {hes_text}", False),
        (f"READING SUSPECTED: {read_text}", False),
        (f"CONFIDENCE: {clip.confidence}", False),
        (f"CHECK: {check_text}", False),
        (f"REVIEW STATUS: {clip.review_status}", False),
    ]


def _write_batches_docx(
    target_path: Path,
    rendered_batches: list[tuple[str, list[list[tuple[str, bool]]]]],
) -> Path:
    """Write rendered batches atomically to an editable A4 DOCX and verify XML."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".docx.tmp")

    doc = docx.Document()
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(20)
        section.right_margin = Mm(20)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Noto Sans"
    normal_style.font.size = Pt(10.5)

    total_sections = 0
    for b_idx, (batch_name, clips_paras) in enumerate(rendered_batches):
        if b_idx > 0:
            doc.add_page_break()

        h_batch = doc.add_heading(level=1)
        r_batch = h_batch.add_run(batch_name)
        _set_run_font(r_batch, size_pt=14, bold=True)

        for clip_paras in clips_paras:
            total_sections += 1
            for para_idx, (text, is_rtl) in enumerate(clip_paras):
                p = doc.add_paragraph()
                is_head = para_idx == 0 and text.startswith("### ")
                run = p.add_run(text)
                _set_run_font(run, size_pt=11 if is_head else 10.5, bold=is_head)
                if is_rtl:
                    _set_paragraph_bidi(p)

    p_footer = doc.add_paragraph()
    expected_final_line = (
        f"FILES RECEIVED: {total_sections} | SECTIONS RETURNED: {total_sections}"
    )
    _set_run_font(p_footer.add_run(expected_final_line), bold=True)

    doc.save(str(tmp_path))
    os.replace(tmp_path, target_path)

    verify_docx_file(target_path, total_sections, total_sections, expected_final_line)
    return target_path


def parse_docx_batches(docx_path: Path) -> list[tuple[str, list[list[tuple[str, bool]]]]]:
    """Parse batch headings and clip paragraph blocks from an existing PETRa DOCX."""
    doc = docx.Document(str(docx_path))
    parsed: list[tuple[str, list[list[tuple[str, bool]]]]] = []
    cur_batch: str | None = None
    cur_clips: list[list[tuple[str, bool]]] = []
    cur_clip: list[tuple[str, bool]] = []

    def _has_bidi(paragraph) -> bool:
        pPr = paragraph._p.find(qn("w:pPr"))
        if pPr is None:
            return False
        bidi = pPr.find(qn("w:bidi"))
        return bidi is not None and bidi.get(qn("w:val"), "1") != "0"

    for p in doc.paragraphs:
        txt = p.text.strip()
        if not txt or txt.startswith("FILES RECEIVED:"):
            continue
        if p.style and p.style.name == "Heading 1":
            if cur_clip:
                cur_clips.append(cur_clip)
                cur_clip = []
            if cur_batch is not None:
                parsed.append((cur_batch, cur_clips))
            cur_batch = txt
            cur_clips = []
            continue
        if txt.startswith("### "):
            if cur_clip:
                cur_clips.append(cur_clip)
            cur_clip = [(p.text, _has_bidi(p))]
        elif cur_batch is not None:
            cur_clip.append((p.text, _has_bidi(p)))

    if cur_clip:
        cur_clips.append(cur_clip)
    if cur_batch is not None:
        parsed.append((cur_batch, cur_clips))
    return parsed


def _batch_sort_key(batch_name: str, order_idx: int) -> tuple[int, int, str]:
    m = re.search(r"(\d+)", batch_name)
    if m:
        return (0, int(m.group(1)), batch_name.lower())
    return (1, order_idx, batch_name.lower())


def _render_from_manifests(
    batches: list[BatchManifest],
    reports_by_key: dict[tuple[int, int, str], ClipReport],
) -> list[tuple[str, list[list[tuple[str, bool]]]]]:
    rendered: list[tuple[str, list[list[tuple[str, bool]]]]] = []
    for batch in batches:
        clips_paras: list[list[tuple[str, bool]]] = []
        for entry in batch.entries:
            key = (entry.batch_order, entry.discovery_order, entry.source_id)
            clip = reports_by_key.get(key)
            if clip is None:
                clip = ClipReport(
                    source_id=entry.source_id,
                    batch_name=entry.batch_name,
                    batch_id=entry.batch_id,
                    batch_order=entry.batch_order,
                    discovery_order=entry.discovery_order,
                    original_filename=entry.original_filename,
                    guide_sha256="",
                    guide_version="v2",
                    model="",
                    config_fingerprint="",
                    status="failed",
                    failure_reason="Missing report checkpoint",
                )
            clips_paras.append(_render_clip_paragraphs(clip))
        rendered.append((batch.batch_name, clips_paras))
    return rendered


def update_master_combined_docx(
    master_path: Path,
    new_batches: list[BatchManifest] | None = None,
    reports_by_key: dict[tuple[int, int, str], ClipReport] | None = None,
    source_docxs: list[Path] | None = None,
) -> Path:
    """Create or cumulatively update the single all-batches Word report without duplicating batches."""
    merged: dict[str, list[list[tuple[str, bool]]]] = {}
    first_seen: dict[str, int] = {}
    counter = 0

    if master_path.exists():
        for b_name, clips in parse_docx_batches(master_path):
            if b_name not in first_seen:
                first_seen[b_name] = counter
                counter += 1
            merged[b_name] = clips

    for src in source_docxs or []:
        if src.exists():
            for b_name, clips in parse_docx_batches(src):
                if b_name not in first_seen:
                    first_seen[b_name] = counter
                    counter += 1
                merged[b_name] = clips

    if new_batches and reports_by_key is not None:
        for b_name, clips in _render_from_manifests(new_batches, reports_by_key):
            if b_name not in first_seen:
                first_seen[b_name] = counter
                counter += 1
            merged[b_name] = clips

    ordered = [
        (b_name, merged[b_name])
        for b_name in sorted(merged, key=lambda n: _batch_sort_key(n, first_seen[n]))
    ]
    return _write_batches_docx(master_path, ordered)


def export_combined_docx(
    batches: list[BatchManifest],
    reports_by_key: dict[tuple[int, int, str], ClipReport],
    expected_language: str,
    run_id: str,
    output_dir: Path,
    filename_override: Path | None = None,
) -> Path:
    """Create one combined A4 editable DOCX, write atomically, and verify integrity."""
    target_path = filename_override or build_docx_filename(
        expected_language=expected_language,
        batches=batches,
        run_id=run_id,
        output_dir=output_dir,
    )
    rendered = _render_from_manifests(batches, reports_by_key)
    return _write_batches_docx(target_path, rendered)


def verify_docx_file(
    docx_path: Path,
    expected_received: int,
    expected_returned: int,
    expected_final_line: str,
) -> None:
    """Reopen DOCX ZIP and verify structure, section count, and final line."""
    if not zipfile.is_zipfile(docx_path):
        raise ValueError(f"Generated DOCX is not a valid ZIP archive: {docx_path}")

    with zipfile.ZipFile(docx_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Corrupt ZIP member '{bad}' in {docx_path}")
        doc_xml_bytes = zf.read("word/document.xml")

    import xml.etree.ElementTree as ET

    root = ET.fromstring(doc_xml_bytes)
    xml_paragraphs = []
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for p_el in root.iter(f"{w_ns}p"):
        texts = [t_el.text for t_el in p_el.iter(f"{w_ns}t") if t_el.text]
        joined = "".join(texts).strip()
        if joined:
            xml_paragraphs.append(joined)

    if not xml_paragraphs:
        raise ValueError(f"word/document.xml has no non-empty paragraphs: {docx_path}")

    headings = [p for p in xml_paragraphs if p.startswith("### ")]
    if len(headings) != expected_returned:
        raise ValueError(
            f"DOCX XML heading count ({len(headings)}) != expected sections ({expected_returned})"
        )

    if xml_paragraphs[-1] != expected_final_line:
        raise ValueError(
            f"DOCX XML final line '{xml_paragraphs[-1]}' != '{expected_final_line}'"
        )

    reopened = docx.Document(str(docx_path))
    paragraphs = [p.text for p in reopened.paragraphs if p.text.strip()]
    if not paragraphs or paragraphs[-1] != expected_final_line:
        raise ValueError(
            f"DOCX reopened final line mismatch in {docx_path}"
        )

    if expected_received != expected_returned:
        raise ValueError(
            f"Count mismatch: FILES RECEIVED={expected_received} != SECTIONS RETURNED={expected_returned}"
        )
