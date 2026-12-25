"""Google Drive URL parsing, folder enumeration, download, and manifest construction."""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gdown

from petra.guide import SUPPORTED_AUDIO_EXTENSIONS, sha256_file
from petra.schema import ClipManifestEntry

FOLDER_URL_REGEX = re.compile(
    r"https?://drive\.google\.com/(?:drive/(?:u/\d+/)?folders/|folderview\?id=)([A-Za-z0-9_-]+)(?:[^\s,;]*)"
)
ID_PARAM_REGEX = re.compile(r"[?&]id=([A-Za-z0-9_-]+)")
RAW_ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{15,}$")

NON_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".txt",
        ".md",
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".csv",
        ".tsv",
        ".json",
        ".xml",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".zip",
        ".tar",
        ".gz",
        ".srt",
        ".vtt",
    }
)


@dataclass
class BatchDiscovery:
    """Metadata for a single discovered Google Drive batch folder."""

    batch_order: int
    batch_id: str
    batch_name: str
    source_url: str
    enumeration_complete: bool = True
    enumeration_warning: str | None = None
    order_basis: str = "natural_filename_fallback"
    ignored_non_audio: list[str] = field(default_factory=list)
    entries: list[ClipManifestEntry] = field(default_factory=list)


def natural_sort_key(text: str) -> list[int | str]:
    """Deterministic natural filename sort key."""
    parts = re.split(r"(\d+)", text.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def extract_drive_folder_ids(raw_inputs: list[str] | str) -> list[tuple[str, str]]:
    """Parse plain natural-language text or CLI args into [(folder_id, url), ...]."""
    if isinstance(raw_inputs, str):
        tokens = [raw_inputs]
    else:
        tokens = raw_inputs

    combined = "\n".join(tokens)
    seen: set[str] = set()
    results: list[tuple[str, str]] = []

    for match in FOLDER_URL_REGEX.finditer(combined):
        fid = match.group(1)
        url = match.group(0).rstrip(").;,")
        if fid not in seen:
            seen.add(fid)
            results.append((fid, url))

    if not results:
        for tok in re.split(r"[\s,;]+", combined.strip()):
            if not tok:
                continue
            m = ID_PARAM_REGEX.search(tok)
            if m:
                fid = m.group(1)
                if fid not in seen:
                    seen.add(fid)
                    results.append((fid, tok))
            elif RAW_ID_REGEX.match(tok):
                if tok not in seen:
                    seen.add(tok)
                    results.append((tok, f"https://drive.google.com/drive/folders/{tok}"))

    return results


def _is_likely_audio_filename(name: str) -> bool:
    ext = Path(name).suffix.lower()
    if ext in NON_AUDIO_EXTENSIONS:
        return False
    if ext in SUPPORTED_AUDIO_EXTENSIONS:
        return True
    # Unknown extension: let ffprobe/PyAV decide unless clearly non-audio
    return ext != ""


def _enumerate_with_drive_api(folder_id: str) -> tuple[str, list[dict[str, Any]], bool] | None:
    """Use official Drive v3 API with pagination if credentials/API key are available."""
    api_key = os.environ.get("GOOGLE_DRIVE_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    creds = None
    cred_path = Path("credentials/drive_service_account.json")
    token_path = Path("credentials/drive_token.json")

    try:
        from googleapiclient.discovery import build
    except ImportError:
        return None

    if cred_path.exists():
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            str(cred_path), scopes=["https://www.googleapis.com/auth/drive.readonly"]
        )
    elif token_path.exists():
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_file(
            str(token_path), scopes=["https://www.googleapis.com/auth/drive.readonly"]
        )

    if creds is None and not api_key:
        return None

    service = build("drive", "v3", credentials=creds, developerKey=api_key if creds is None else None)
    meta = service.files().get(fileId=folder_id, fields="id,name", supportsAllDrives=True).execute()
    root_name = meta.get("name", folder_id)

    collected: list[dict[str, Any]] = []

    def walk(fid: str, prefix: str) -> None:
        page_token: str | None = None
        while True:
            resp = (
                service.files()
                .list(
                    q=f"'{fid}' in parents and trashed = false",
                    fields="nextPageToken, files(id, name, mimeType, size, createdTime)",
                    orderBy="createdTime,name",
                    pageSize=1000,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            for item in resp.get("files", []):
                mime = item.get("mimeType", "")
                name = item["name"]
                rel = f"{prefix}/{name}" if prefix else name
                if mime == "application/vnd.google-apps.folder":
                    walk(item["id"], rel)
                else:
                    collected.append(
                        {
                            "id": item["id"],
                            "name": name,
                            "rel_path": rel,
                            "size": int(item["size"]) if item.get("size") else None,
                            "created_time": item.get("createdTime"),
                        }
                    )
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

    walk(folder_id, "")
    return root_name, collected, True


def enumerate_drive_folder(
    folder_id: str,
    folder_url: str,
    batch_order: int,
    max_retries: int = 3,
) -> BatchDiscovery:
    """Enumerate all audio files in a Google Drive folder, preserving order."""
    # Try authenticated/API-key Drive v3 enumeration first if available
    try:
        api_res = _enumerate_with_drive_api(folder_id)
    except Exception:
        api_res = None

    if api_res is not None:
        batch_name, items, complete = api_res
        batch = BatchDiscovery(
            batch_order=batch_order,
            batch_id=folder_id,
            batch_name=batch_name,
            source_url=folder_url,
            enumeration_complete=complete,
            order_basis="drive_api_created_time",
        )
        for idx, item in enumerate(items, start=1):
            if not _is_likely_audio_filename(item["name"]):
                batch.ignored_non_audio.append(item["rel_path"])
                continue
            batch.entries.append(
                ClipManifestEntry(
                    source_id=item["id"],
                    batch_name=batch_name,
                    batch_id=folder_id,
                    batch_order=batch_order,
                    discovery_order=idx,
                    original_filename=item["name"],
                    relative_path=item["rel_path"],
                    bytes_size=item.get("size"),
                )
            )
        return batch

    # Fallback: Direct Drive folder HTML DOM inspection (preserves exact folder order & checks pagination token)
    try:
        import requests
        from bs4 import BeautifulSoup

        resp = requests.get(
            f"https://drive.google.com/drive/folders/{folder_id}",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        if resp.status_code == 200 and "<!DOCTYPE" in resp.text[:200].upper():
            html = resp.text
            has_next_token = (
                "data-next-page-token" in html and 'data-next-page-token=""' not in html
            ) or ('"nextPageToken"' in html)
            soup = BeautifulSoup(html, "html.parser")
            batch_name = f"folder_{folder_id}"
            title_el = soup.find("title")
            if title_el and title_el.text:
                batch_name = (
                    re.sub(r"\s*[-\u2013\u2014]\s*Google Drive\s*$", "", title_el.text).strip()
                    or batch_name
                )

            dom_items: list[tuple[str, str]] = []
            seen_ids: set[str] = set()
            for el in soup.find_all(attrs={"data-id": True}):
                fid = str(el.get("data-id", "")).strip()
                if not fid or fid == folder_id or fid in seen_ids:
                    continue
                fname = ""
                tooltip_el = el.find(attrs={"data-tooltip": True})
                if tooltip_el:
                    # Inner text holds the exact filename without "Audio"/"Shared" suffix
                    parts = [s.strip() for s in tooltip_el.stripped_strings if s.strip()]
                    for part in parts:
                        if part not in ("Audio", "Video", "Image", "Text", "Unknown File", "Folder", "Shared"):
                            fname = part
                            break
                if not fname:
                    lbl_child = el.find(attrs={"aria-label": True})
                    raw_lbl = str(el.get("aria-label") or (lbl_child.get("aria-label") if lbl_child else "") or "").strip()
                    fname = re.sub(
                        r"\s+(?:Audio|Video|Image|Text|Unknown File|Google Drive Folder|Folder|Shared)(?:\s+Shared)?$",
                        "",
                        raw_lbl,
                    ).strip()
                if fname and fid not in seen_ids:
                    seen_ids.add(fid)
                    dom_items.append((fid, fname))

            if dom_items:
                batch = BatchDiscovery(
                    batch_order=batch_order,
                    batch_id=folder_id,
                    batch_name=batch_name,
                    source_url=folder_url,
                    enumeration_complete=not has_next_token and len(dom_items) < 50,
                    enumeration_warning=(
                        "Drive folder HTML indicates pagination token or >=50 entries; total may be incomplete."
                        if (has_next_token or len(dom_items) >= 50)
                        else None
                    ),
                    order_basis="drive_dom_order",
                )
                for idx, (fid, fname) in enumerate(dom_items, start=1):
                    is_audio = _is_likely_audio_filename(fname)
                    entry = ClipManifestEntry(
                        source_id=fid,
                        batch_name=batch_name,
                        batch_id=folder_id,
                        batch_order=batch_order,
                        discovery_order=idx,
                        original_filename=fname,
                        relative_path=fname,
                        download_error=None if is_audio else f"Non-audio file ({Path(fname).suffix or 'no extension'})",
                    )
                    if not is_audio:
                        batch.ignored_non_audio.append(fname)
                    batch.entries.append(entry)
                return batch
    except Exception:
        pass

    # Secondary fallback: gdown public folder enumeration
    last_err: Exception | None = None
    files_list = None
    for attempt in range(max_retries + 1):
        try:
            files_list = gdown.download_folder(
                url=folder_url,
                skip_download=True,
                quiet=True,
                use_cookies=True,
            )
            break
        except Exception as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(min(2**attempt, 8))

    if files_list is None:
        return BatchDiscovery(
            batch_order=batch_order,
            batch_id=folder_id,
            batch_name=f"folder_{folder_id}",
            source_url=folder_url,
            enumeration_complete=False,
            enumeration_warning=f"Folder could not be enumerated (total unknown): {last_err}",
        )

    batch_name = f"folder_{folder_id}"
    if files_list:
        first_local = Path(files_list[0].local_path)
        first_rel = Path(files_list[0].path)
        # gdown builds local_path = <cwd>/<folder_name>/<rel_path>
        parts_to_strip = len(first_rel.parts)
        if parts_to_strip < len(first_local.parts):
            batch_name = first_local.parts[-(parts_to_strip + 1)]

    enum_complete = True
    enum_warning = None
    if len(files_list) >= 50:
        enum_complete = False
        enum_warning = (
            "Public gdown folder enumeration returned >=50 entries (Google Drive web limit); "
            "total folder count may be incomplete without Drive API credentials."
        )

    # Sort deterministically by natural relative path since public HTML scraping lacks upload order
    sorted_items = sorted(files_list, key=lambda x: natural_sort_key(x.path))
    batch = BatchDiscovery(
        batch_order=batch_order,
        batch_id=folder_id,
        batch_name=batch_name,
        source_url=folder_url,
        enumeration_complete=enum_complete,
        enumeration_warning=enum_warning,
        order_basis="natural_filename_fallback",
    )

    audio_idx = 0
    for item in sorted_items:
        orig_name = Path(item.path).name
        if not _is_likely_audio_filename(orig_name):
            batch.ignored_non_audio.append(item.path)
            continue
        audio_idx += 1
        batch.entries.append(
            ClipManifestEntry(
                source_id=item.id,
                batch_name=batch_name,
                batch_id=folder_id,
                batch_order=batch_order,
                discovery_order=audio_idx,
                original_filename=orig_name,
                relative_path=item.path,
            )
        )
    return batch


def download_batch_entries(
    batch: BatchDiscovery,
    input_root: Path,
    max_retries: int = 3,
) -> BatchDiscovery:
    """Download every discovered entry using safe internal ID paths, retaining exact original names."""
    batch_dir = input_root / f"{batch.batch_order:02d}_{batch.batch_id}"
    batch_dir.mkdir(parents=True, exist_ok=True)

    total = len(batch.entries)
    for idx, entry in enumerate(batch.entries, start=1):
        if entry.download_error:
            print(f"  [{idx}/{total}] {entry.original_filename} -> SKIPPED ({entry.download_error})")
            continue

        # Store as NN_<source_id>_<exact_filename> so duplicate filenames never collide
        dest_path = batch_dir / f"{idx:02d}_{entry.source_id}_{entry.original_filename}"

        if dest_path.exists() and dest_path.stat().st_size > 0:
            head = dest_path.read_bytes()[:64].lstrip().lower()
            if not head.startswith(b"<!doctype") and not head.startswith(b"<html"):
                entry.local_path = str(dest_path)
                entry.bytes_size = dest_path.stat().st_size
                entry.sha256 = sha256_file(dest_path)
                continue

        last_err: str | None = None
        downloaded = False
        for attempt in range(max_retries + 1):
            try:
                out = gdown.download(
                    id=entry.source_id,
                    output=str(dest_path),
                    quiet=True,
                )
                if out and Path(out).exists() and Path(out).stat().st_size > 0:
                    head = Path(out).read_bytes()[:64].lstrip().lower()
                    if head.startswith(b"<!doctype") or head.startswith(b"<html"):
                        Path(out).unlink(missing_ok=True)
                        last_err = "Downloaded HTML interstitial instead of binary audio"
                    else:
                        downloaded = True
                        break
                else:
                    last_err = "gdown returned empty or missing file"
            except TypeError:
                raise
            except Exception as exc:
                last_err = str(exc)
            if attempt < max_retries:
                time.sleep(min(2**attempt, 8))

        if downloaded:
            entry.local_path = str(dest_path)
            entry.bytes_size = dest_path.stat().st_size
            entry.sha256 = sha256_file(dest_path)
            entry.download_error = None
            print(f"  [{idx}/{total}] {entry.original_filename} ({entry.bytes_size} bytes)")
        else:
            entry.download_error = f"Download failed for Drive ID {entry.source_id}: {last_err}"
            print(f"  [{idx}/{total}] {entry.original_filename} -> FAILED: {last_err}")

    return batch


def mark_content_duplicates(batches: list[BatchDiscovery]) -> dict[str, str]:
    """Identify byte-identical SHA-256 content within/across batches without omitting entries."""
    first_seen: dict[str, str] = {}
    duplicates: dict[str, str] = {}
    for batch in batches:
        for entry in batch.entries:
            if not entry.sha256:
                continue
            if entry.sha256 in first_seen:
                canonical_id = first_seen[entry.sha256]
                entry.duplicate_of_source_id = canonical_id
                duplicates[entry.source_id] = canonical_id
            else:
                first_seen[entry.sha256] = entry.source_id
    return duplicates
