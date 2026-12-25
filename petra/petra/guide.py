"""Authoritative PETRa guide extraction, hashing, and canonical constants."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import docx
from docx.document import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

GUIDE_DOCX_DEFAULT = Path("PETRa_Multilingual_Guide_v2.docx")
GUIDE_EXTRACTED_DEFAULT = Path("config/guide_extracted.txt")
GUIDE_META_DEFAULT = Path("config/guide_meta.json")
GUIDE_VERSION = "v2"

PROBLEM_LABELS: tuple[str, ...] = (
    "Unintelligible",
    "Music",
    "Audible speech",
    "Silence over 10 s",
    "Not one take",
    "Distorted",
    "Wrong language",
    "Too short",
)

NOTE_LABELS: tuple[str, ...] = (
    "Pause over 5 s",
    "Codeswitching",
    "Noise",
)

NOISE_SUBTYPES: tuple[str, ...] = (
    "Non-audible speech",
    "Animal",
    "Machine",
    "Other",
)

FLAG_LABELS: tuple[str, ...] = (
    "Personal info",
    "Offensive",
    "Copyrighted",
    "Public figure",
)

ALLOWED_STANDALONE_TAGS: frozenset[str] = frozenset(
    {
        "<laugh>",
        "<gasp>",
        "<cough>",
        "<swallow>",
        "<cry>",
        "<gag>",
        "<throatclear>",
        "<inaudible>",
        "<chatter>",
    }
)

ALLOWED_SPAN_TAGS: frozenset[str] = frozenset({"<noise>", "</noise>"})

CONFIDENCE_LEVELS: tuple[str, ...] = ("high", "medium", "low")

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".wav",
        ".mp3",
        ".flac",
        ".m4a",
        ".aac",
        ".ogg",
        ".oga",
        ".opus",
        ".webm",
        ".wma",
        ".amr",
        ".3gp",
        ".spx",
        ".aiff",
        ".aif",
        ".mka",
    }
)

RTL_LANGUAGES: frozenset[str] = frozenset(
    {
        "pashto",
        "arabic",
        "persian",
        "farsi",
        "dari",
        "urdu",
        "hebrew",
        "sindhi",
        "uyghur",
        "kurdish",
    }
)


@dataclass(frozen=True)
class GuideBundle:
    """Extracted guide text and provenance hashes."""

    text: str
    docx_sha256: str
    text_sha256: str
    version: str
    paragraph_count: int
    table_count: int


def _iter_block_items(parent: Document) -> Iterator[Paragraph | Table]:
    parent_elm = parent.element.body
    for child in parent_elm.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, parent)
        elif isinstance(child, CT_Tbl):
            yield Table(child, parent)


def sha256_file(path: Path) -> str:
    """Return hex SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_guide(
    docx_path: Path = GUIDE_DOCX_DEFAULT,
    output_txt: Path = GUIDE_EXTRACTED_DEFAULT,
    output_meta: Path = GUIDE_META_DEFAULT,
    write_files: bool = True,
) -> GuideBundle:
    """Extract every paragraph and table from the PETRa DOCX guide in exact order."""
    if not docx_path.exists():
        raise FileNotFoundError(f"Authoritative guide not found: {docx_path}")

    docx_hash = sha256_file(docx_path)
    doc = docx.Document(str(docx_path))

    lines: list[str] = []
    paragraph_count = 0
    table_count = 0

    for block in _iter_block_items(doc):
        if isinstance(block, Paragraph):
            paragraph_count += 1
            text = block.text.strip()
            if text:
                style = block.style.name if block.style else "Normal"
                if style.startswith("Heading"):
                    level = style.replace("Heading", "").strip()
                    prefix = "#" * int(level) if level.isdigit() else "##"
                    lines.append(f"{prefix} {text}")
                elif style == "Title":
                    lines.append(f"# {text}")
                elif "Bullet" in style:
                    lines.append(f"- {text}")
                else:
                    lines.append(text)
        elif isinstance(block, Table):
            table_count += 1
            lines.append("[TABLE]")
            for row in block.rows:
                cells = [" ".join(c.text.split()) for c in row.cells]
                lines.append(" | ".join(cells))
            lines.append("[/TABLE]")

    extracted_text = "\n".join(lines) + "\n"
    text_hash = hashlib.sha256(extracted_text.encode("utf-8")).hexdigest()

    if write_files:
        output_txt.parent.mkdir(parents=True, exist_ok=True)
        output_txt.write_text(extracted_text, encoding="utf-8")
        meta = {
            "source_docx": str(docx_path),
            "version": GUIDE_VERSION,
            "docx_sha256": docx_hash,
            "text_sha256": text_hash,
            "paragraph_count": paragraph_count,
            "table_count": table_count,
        }
        output_meta.parent.mkdir(parents=True, exist_ok=True)
        output_meta.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    return GuideBundle(
        text=extracted_text,
        docx_sha256=docx_hash,
        text_sha256=text_hash,
        version=GUIDE_VERSION,
        paragraph_count=paragraph_count,
        table_count=table_count,
    )


def load_or_extract_guide(
    docx_path: Path = GUIDE_DOCX_DEFAULT,
    extracted_path: Path = GUIDE_EXTRACTED_DEFAULT,
    meta_path: Path = GUIDE_META_DEFAULT,
) -> GuideBundle:
    """Load cached extracted guide if hashes match source DOCX, otherwise re-extract."""
    if docx_path.exists():
        current_docx_hash = sha256_file(docx_path)
        if extracted_path.exists() and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("docx_sha256") == current_docx_hash:
                    text = extracted_path.read_text(encoding="utf-8")
                    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                    if meta.get("text_sha256") == text_hash:
                        return GuideBundle(
                            text=text,
                            docx_sha256=current_docx_hash,
                            text_sha256=text_hash,
                            version=meta.get("version", GUIDE_VERSION),
                            paragraph_count=int(meta.get("paragraph_count", 0)),
                            table_count=int(meta.get("table_count", 0)),
                        )
            except (json.JSONDecodeError, OSError, ValueError):
                pass
        return extract_guide(docx_path, extracted_path, meta_path, write_files=True)

    if extracted_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        text = extracted_path.read_text(encoding="utf-8")
        return GuideBundle(
            text=text,
            docx_sha256=meta["docx_sha256"],
            text_sha256=meta["text_sha256"],
            version=meta.get("version", GUIDE_VERSION),
            paragraph_count=int(meta.get("paragraph_count", 0)),
            table_count=int(meta.get("table_count", 0)),
        )

    raise FileNotFoundError(
        f"Neither {docx_path} nor extracted guide {extracted_path} exists."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract authoritative PETRa guide.")
    parser.add_argument("--extract", action="store_true", help="Extract DOCX guide to UTF-8")
    parser.add_argument("--docx", type=Path, default=GUIDE_DOCX_DEFAULT)
    args = parser.parse_args()
    if args.extract:
        bundle = extract_guide(args.docx)
        print(
            f"Extracted guide {bundle.version}: {bundle.paragraph_count} paragraphs, "
            f"{bundle.table_count} tables, docx_sha256={bundle.docx_sha256[:12]}..."
        )


if __name__ == "__main__":
    main()
