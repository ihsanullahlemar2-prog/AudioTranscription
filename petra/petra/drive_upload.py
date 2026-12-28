"""Optional authorized Google Drive upload for completed DOCX reports."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

FOLDER_ID_RE = re.compile(r"(?:folders/|id=)([A-Za-z0-9_-]+)")


@dataclass(frozen=True)
class DriveUploadResult:
    """Verified remote upload metadata."""

    file_id: str
    name: str
    size_bytes: int
    md5_checksum: str | None
    web_view_link: str


def _parse_folder_id(folder_ref: str) -> str:
    m = FOLDER_ID_RE.search(folder_ref)
    if m:
        return m.group(1)
    return folder_ref.strip()


def _md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def upload_docx_to_drive(
    local_docx: Path,
    destination_folder: str,
    source_batch_ids: set[str] | None = None,
    allow_source_folder: bool = False,
) -> DriveUploadResult:
    """Upload DOCX to a separate authorized writable Google Drive destination and verify."""
    if not local_docx.exists():
        raise FileNotFoundError(f"DOCX file not found: {local_docx}")

    dest_id = _parse_folder_id(destination_folder)
    if not dest_id:
        raise ValueError("Missing authorized Drive destination folder ID/URL.")

    if source_batch_ids and dest_id in source_batch_ids and not allow_source_folder:
        raise PermissionError(
            "Refusing to upload to a source input folder without explicit authorization."
        )

    cred_sa = Path("credentials/drive_service_account.json")
    cred_tok = Path("credentials/drive_token.json")

    creds = None
    if cred_sa.exists():
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            str(cred_sa), scopes=["https://www.googleapis.com/auth/drive.file"]
        )
    elif cred_tok.exists():
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_file(
            str(cred_tok), scopes=["https://www.googleapis.com/auth/drive.file"]
        )

    if creds is not None:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        service = build("drive", "v3", credentials=creds)
        file_meta = {"name": local_docx.name, "parents": [dest_id]}
        media = MediaFileUpload(
            str(local_docx),
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            resumable=True,
        )
        created = (
            service.files()
            .create(
                body=file_meta,
                media_body=media,
                fields="id,name,size,md5Checksum,webViewLink",
                supportsAllDrives=True,
            )
            .execute()
        )
        remote_id = created["id"]
        verified = (
            service.files()
            .get(
                fileId=remote_id,
                fields="id,name,size,md5Checksum,webViewLink",
                supportsAllDrives=True,
            )
            .execute()
        )
        local_md5 = _md5_file(local_docx)
        remote_md5 = verified.get("md5Checksum")
        if remote_md5 and remote_md5 != local_md5:
            raise IOError(
                f"Drive upload checksum mismatch: local={local_md5}, remote={remote_md5}"
            )
        return DriveUploadResult(
            file_id=verified["id"],
            name=verified["name"],
            size_bytes=int(verified.get("size", local_docx.stat().st_size)),
            md5_checksum=remote_md5,
            web_view_link=verified.get(
                "webViewLink", f"https://drive.google.com/file/d/{remote_id}/view"
            ),
        )

    # Fallback: configured rclone remote (e.g., gdrive:<folder>)
    if shutil.which("rclone") and ":" in destination_folder:
        subprocess.run(
            ["rclone", "copyto", str(local_docx), f"{destination_folder.rstrip('/')}/{local_docx.name}"],
            check=True,
        )
        return DriveUploadResult(
            file_id="rclone",
            name=local_docx.name,
            size_bytes=local_docx.stat().st_size,
            md5_checksum=_md5_file(local_docx),
            web_view_link=f"{destination_folder.rstrip('/')}/{local_docx.name}",
        )

    raise PermissionError(
        "No authorized writable Google Drive credentials found "
        "(expected credentials/drive_token.json, credentials/drive_service_account.json, "
        "or configured rclone remote). Local DOCX preserved."
    )
