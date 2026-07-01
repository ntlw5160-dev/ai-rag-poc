from __future__ import annotations

import re
import struct
import zlib
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.services.pdf_service import _clean_pdf_text, _looks_extracted, extract_pdf_text

HWPTAG_PARA_TEXT = 67
_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm", ".rtf"}
_DOCX_EXTENSIONS = {".docx"}
_HWP_EXTENSIONS = {".hwp"}
_HWPX_EXTENSIONS = {".hwpx"}


def _resolve_extension(file_path: str, original_file_name: str | None, mime_type: str | None) -> str:
    for candidate in (original_file_name, Path(file_path).name):
        if candidate:
            suffix = Path(candidate).suffix.lower()
            if suffix:
                return suffix
    if mime_type:
        lowered = mime_type.lower()
        if "pdf" in lowered:
            return ".pdf"
        if "hwp" in lowered and "hwpx" in lowered:
            return ".hwpx"
        if "hwp" in lowered:
            return ".hwp"
        if "wordprocessingml" in lowered or lowered.endswith("/docx"):
            return ".docx"
        if lowered.startswith("text/"):
            return ".txt"
    return Path(file_path).suffix.lower()


def _as_pages(text: str, page_size: int = 4000) -> list[tuple[int, str]]:
    cleaned = _clean_pdf_text(text)
    if not cleaned:
        return []
    pages: list[tuple[int, str]] = []
    page_no = 1
    for start in range(0, len(cleaned), page_size):
        chunk = cleaned[start : start + page_size]
        if _looks_extracted(chunk):
            pages.append((page_no, chunk))
            page_no += 1
    return pages


def _failure_page(name: str, message: str) -> list[tuple[int, str]]:
    return [(1, f"{name}: {message}")]


def _decode_hwp_para_text(payload: bytes) -> str:
    chars: list[str] = []
    index = 0
    while index + 1 < len(payload):
        code = struct.unpack_from("<H", payload, index)[0]
        index += 2
        if code == 0:
            break
        if 0 <= code <= 0x1F:
            if code in {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}:
                index += 14
            continue
        chars.append(chr(code))
    return "".join(chars)


def _extract_hwp5_text(file_path: str) -> str:
    import olefile

    if not olefile.isOleFile(file_path):
        raise ValueError("HWP(OLE) 형식이 아닙니다.")

    ole = olefile.OleFileIO(file_path)
    if ole.exists("PrvText"):
        preview = ole.openstream("PrvText").read().decode("utf-16-le", errors="ignore").strip()
        if len(preview) >= 8:
            return preview

    paragraphs: list[str] = []
    for entry in ole.listdir():
        if entry[0] != "BodyText":
            continue
        stream_name = "/".join(entry)
        compressed = ole.openstream(stream_name).read()
        try:
            data = zlib.decompress(compressed, -15)
        except zlib.error:
            continue

        pos = 0
        while pos + 4 <= len(data):
            header = struct.unpack_from("<I", data, pos)[0]
            tag = header & 0x3FF
            size = (header >> 20) & 0xFFF
            pos += 4
            if size == 0xFFF:
                if pos + 4 > len(data):
                    break
                size = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            payload = data[pos : pos + size]
            pos += size
            if tag != HWPTAG_PARA_TEXT or not payload:
                continue
            text = _decode_hwp_para_text(payload).strip()
            if text:
                paragraphs.append(text)

    text = "\n".join(paragraphs).strip()
    if text:
        return text
    raise ValueError("HWP 본문 텍스트를 추출하지 못했습니다.")


def _extract_hwpx_text(file_path: str) -> str:
    sections: list[str] = []
    with zipfile.ZipFile(file_path) as archive:
        section_names = sorted(
            name
            for name in archive.namelist()
            if name.startswith("Contents/section") and name.endswith(".xml")
        )
        for name in section_names:
            root = ET.fromstring(archive.read(name))
            parts: list[str] = []
            for element in root.iter():
                local_name = element.tag.split("}")[-1]
                if local_name != "t":
                    continue
                if element.text:
                    parts.append(element.text)
                if element.tail:
                    parts.append(element.tail)
            section_text = "".join(parts).strip()
            if section_text:
                sections.append(section_text)

    text = "\n\n".join(sections).strip()
    if text:
        return text
    raise ValueError("HWPX 본문 텍스트를 추출하지 못했습니다.")


def _extract_docx_text(file_path: str) -> str:
    from docx import Document

    document = Document(file_path)
    paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    text = "\n".join(paragraphs).strip()
    if text:
        return text
    raise ValueError("DOCX 본문 텍스트를 추출하지 못했습니다.")


def _extract_plain_text(file_path: str) -> str:
    raw = Path(file_path).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp949", "euc-kr", "latin-1"):
        try:
            text = raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
        if text:
            return text
    raise ValueError("텍스트 파일을 디코딩하지 못했습니다.")


def extract_document_text(
    file_path: str,
    *,
    original_file_name: str | None = None,
    mime_type: str | None = None,
) -> list[tuple[int, str]]:
    """Extract page-like text chunks from PDF, HWP/HWPX, DOCX, and plain-text files."""
    name = original_file_name or Path(file_path).name
    extension = _resolve_extension(file_path, original_file_name, mime_type)

    try:
        if extension == ".pdf":
            return extract_pdf_text(file_path)
        if extension in _HWP_EXTENSIONS:
            pages = _as_pages(_extract_hwp5_text(file_path))
        elif extension in _HWPX_EXTENSIONS:
            pages = _as_pages(_extract_hwpx_text(file_path))
        elif extension in _DOCX_EXTENSIONS:
            pages = _as_pages(_extract_docx_text(file_path))
        elif extension in _TEXT_EXTENSIONS:
            pages = _as_pages(_extract_plain_text(file_path))
        else:
            pages = _as_pages(_extract_plain_text(file_path))
    except Exception as exc:
        return _failure_page(name, f"텍스트를 추출하지 못했습니다. ({exc})")

    if pages:
        return pages
    return _failure_page(name, "추출된 텍스트가 없습니다. OCR 또는 형식 변환이 필요할 수 있습니다.")
