import os
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.config import settings

CHUNK_SIZE = 1024 * 1024
PDF_CONTENT_TYPES = {"application/pdf", "application/octet-stream", "binary/octet-stream"}


def ensure_upload_dir() -> Path:
    path = Path(settings.upload_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _max_upload_bytes() -> int:
    return settings.max_upload_mb * 1024 * 1024


def _safe_upload_path(file_path: str) -> Path:
    upload_dir = ensure_upload_dir().resolve()
    target = Path(file_path).resolve()
    try:
        target.relative_to(upload_dir)
    except ValueError as exc:
        raise ValueError("업로드 디렉터리 밖의 파일은 처리할 수 없습니다.") from exc
    return target


async def save_upload_file(upload: UploadFile) -> tuple[str, str, int]:
    if not upload.filename or not upload.filename.lower().endswith(".pdf"):
        raise ValueError("PDF 파일만 업로드할 수 있습니다.")
    if upload.content_type and upload.content_type.lower() not in PDF_CONTENT_TYPES:
        raise ValueError("PDF MIME 타입의 파일만 업로드할 수 있습니다.")

    upload_dir = ensure_upload_dir()
    stored_name = f"{uuid.uuid4().hex}.pdf"
    dest = upload_dir / stored_name
    max_bytes = _max_upload_bytes()
    size = 0

    try:
        with open(dest, "wb") as f:
            first_chunk = await upload.read(CHUNK_SIZE)
            if not first_chunk:
                raise ValueError("파일이 비어 있습니다.")
            if not first_chunk.startswith(b"%PDF-"):
                raise ValueError("올바른 PDF 파일이 아닙니다.")

            size += len(first_chunk)
            if size > max_bytes:
                raise ValueError("파일 크기는 {settings.max_upload_mb}MB를 초과할 수 없습니다.")
            f.write(first_chunk)

            while True:
                chunk = await upload.read(CHUNK_SIZE)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("파일 크기는 {settings.max_upload_mb}MB를 초과할 수 없습니다.")
                f.write(chunk)
    except Exception:
        if dest.exists():
            dest.unlink()
        raise
    finally:
        await upload.close()

    return stored_name, str(dest), size




def save_pdf_bytes(file_name: str, content: bytes) -> tuple[str, str, int]:
    if not file_name or not file_name.lower().endswith(".pdf"):
        raise ValueError("PDF 파일만 등록할 수 있습니다.")
    if not content:
        raise ValueError("파일이 비어 있습니다.")
    if not content.startswith(b"%PDF-"):
        raise ValueError("올바른 PDF 파일이 아닙니다.")
    max_bytes = _max_upload_bytes()
    if len(content) > max_bytes:
        raise ValueError(f"파일 크기는 {settings.max_upload_mb}MB를 초과할 수 없습니다.")

    upload_dir = ensure_upload_dir()
    stored_name = f"{uuid.uuid4().hex}.pdf"
    dest = upload_dir / stored_name
    try:
        with open(dest, "wb") as f:
            f.write(content)
    except Exception:
        if dest.exists():
            dest.unlink()
        raise
    return stored_name, str(dest), len(content)

def delete_file(file_path: str) -> None:
    target = _safe_upload_path(file_path)
    if os.path.exists(target):
        os.remove(target)
