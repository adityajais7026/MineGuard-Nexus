"""Modular file storage service (local disk now, interface ready for Cloudflare R2)."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import uuid

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}
ALLOWED_DOCUMENT_TYPES = {
    "application/pdf",
    "text/csv",
    "text/plain",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
ALL_ALLOWED_CONTENT_TYPES = ALLOWED_IMAGE_TYPES | ALLOWED_VIDEO_TYPES | ALLOWED_DOCUMENT_TYPES

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class StoredFileInfo:
    original_filename: str
    stored_path: str
    absolute_path: Path
    content_type: str
    file_size_bytes: int
    checksum_sha256: str
    storage_backend: str


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "upload.bin").name
    cleaned = SAFE_FILENAME_RE.sub("_", base).strip("._")
    return cleaned[:180] or "upload.bin"


def _validate_magic_bytes(content_type: str, data: bytes) -> None:
    """Verify binary file signatures match the declared MIME type to block disguised payloads."""
    head = data[:32]
    if content_type == "image/jpeg":
        if not head.startswith(b"\xff\xd8\xff"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared JPEG image format.",
            )
    elif content_type == "image/png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared PNG image format.",
            )
    elif content_type == "image/webp":
        if not (len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared WebP image format.",
            )
    elif content_type == "application/pdf":
        if not head.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared PDF document format.",
            )
    elif content_type in {"video/mp4", "video/quicktime"}:
        if len(head) < 12 or b"ftyp" not in head[4:12]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared MP4/MOV video format.",
            )
    elif content_type == "video/webm":
        if not head.startswith(b"\x1a\x45\xdf\xa3"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared WebM video format.",
            )
    elif content_type in {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }:
        if not (head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match declared Office OpenXML archive format.",
            )
    elif content_type in {"text/plain", "text/csv"}:
        if b"\x00" in data[:4096]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Binary payload rejected for text/CSV upload.",
            )


class StorageService:
    """Abstracted storage backend supporting local disk with clean extension point for Cloudflare R2."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.root = self.settings.storage_root

    def _ensure_within_root(self, candidate: Path) -> Path:
        root_resolved = self.root.resolve()
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")
        return resolved

    def _validate_upload(
        self,
        file: UploadFile,
        allowed_types: set[str],
        max_mb: int | None = None,
    ) -> str:
        content_type = (file.content_type or "").split(";")[0].strip().lower()
        if content_type not in allowed_types:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file type '{content_type}'. Allowed types: {sorted(allowed_types)}",
            )
        return content_type

    async def save_upload(
        self,
        file: UploadFile,
        category: str,
        allowed_types: set[str] | None = None,
        max_mb: int | None = None,
    ) -> StoredFileInfo:
        allowed = allowed_types or ALL_ALLOWED_CONTENT_TYPES
        content_type = self._validate_upload(file, allowed, max_mb)
        limit_bytes = (max_mb or self.settings.MAX_UPLOAD_SIZE_MB) * 1024 * 1024

        data = await file.read()
        if not data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )
        if len(data) > limit_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {limit_bytes // (1024 * 1024)} MB.",
            )
        _validate_magic_bytes(content_type, data)

        safe_name = sanitize_filename(file.filename or "file")
        unique_name = f"{uuid.uuid4().hex}_{safe_name}"
        safe_category = SAFE_FILENAME_RE.sub("_", category).strip("._") or "general"
        rel_path = Path(safe_category) / unique_name
        abs_path = self._ensure_within_root(self.root / rel_path)

        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(data)

        checksum = hashlib.sha256(data).hexdigest()
        return StoredFileInfo(
            original_filename=safe_name,
            stored_path=rel_path.as_posix(),
            absolute_path=abs_path,
            content_type=content_type,
            file_size_bytes=len(data),
            checksum_sha256=checksum,
            storage_backend=self.settings.STORAGE_BACKEND,
        )

    def save_bytes(self, data: bytes, category: str, filename: str) -> tuple[str, Path]:
        safe_name = sanitize_filename(filename)
        safe_category = SAFE_FILENAME_RE.sub("_", category).strip("._") or "general"
        rel_path = Path(safe_category) / f"{uuid.uuid4().hex}_{safe_name}"
        abs_path = self._ensure_within_root(self.root / rel_path)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(data)
        return rel_path.as_posix(), abs_path

    def resolve_path(self, stored_path: str) -> Path:
        if not stored_path or stored_path.startswith(("/", "\\")) or ".." in Path(stored_path).parts:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file path.")
        candidate = self._ensure_within_root(self.root / stored_path)
        if not candidate.exists() or not candidate.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file not found.")
        return candidate


storage_service = StorageService()
