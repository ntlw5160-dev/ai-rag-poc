import os
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.config import settings


def ensure_upload_dir() -> Path:
    path = Path(settings.upload_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


async def save_upload_file(upload: UploadFile) -> tuple[str, str, int]:
    if not upload.filename or not upload.filename.lower().endswith(".pdf"):
        raise ValueError("PDF 파일만 업로드할 수 있습니다.")

    upload_dir = ensure_upload_dir()
    stored_name = f"{uuid.uuid4().hex}.pdf"
    dest = upload_dir / stored_name

    content = await upload.read()
    if not content:
        raise ValueError("파일이 비어 있습니다.")

    with open(dest, "wb") as f:
        f.write(content)

    return stored_name, str(dest), len(content)


def delete_file(file_path: str) -> None:
    if os.path.exists(file_path):
        os.remove(file_path)
