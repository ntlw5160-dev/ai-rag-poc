from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
import tempfile


_BAD_TEXT_MARKERS = {"\ufffd", "�", "占"}


def _clean_pdf_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\x00", " ")).strip()


def _meaningful_char_count(text: str) -> int:
    return sum(
        1
        for char in text
        if char.isalnum()
        or "\uac00" <= char <= "\ud7a3"
        or "\u3130" <= char <= "\u318f"
    )


def _looks_extracted(text: str) -> bool:
    cleaned = _clean_pdf_text(text)
    if len(cleaned) < 8:
        return False
    suspicious = sum(cleaned.count(marker) for marker in _BAD_TEXT_MARKERS)
    meaningful = _meaningful_char_count(cleaned)
    punctuation_noise = sum(1 for char in cleaned if char in "._=|[]{}")
    if suspicious >= 3:
        return False
    if meaningful < max(6, len(cleaned) * 0.25):
        return False
    if punctuation_noise > meaningful * 2 and meaningful < 30:
        return False
    return True


def _merge_texts(primary: str, secondary: str) -> str:
    primary = _clean_pdf_text(primary)
    secondary = _clean_pdf_text(secondary)
    if not primary:
        return secondary
    if not secondary:
        return primary
    if secondary in primary:
        return primary
    if primary in secondary:
        return secondary
    if _meaningful_char_count(secondary) > _meaningful_char_count(primary) * 1.2:
        return f"{secondary} {primary}"
    return f"{primary} {secondary}"


def _pdfplumber_table_text(page) -> str:
    rows: list[str] = []
    try:
        tables = page.extract_tables() or []
    except Exception:
        return ""
    for table in tables:
        for row in table or []:
            cells = [_clean_pdf_text(str(cell or "")) for cell in row]
            cells = [cell for cell in cells if cell]
            if cells:
                rows.append(" | ".join(cells))
    return "\n".join(rows)


def _extract_with_pdfplumber(file_path: str) -> dict[int, str]:
    try:
        import pdfplumber
    except ImportError:
        return {}

    pages: dict[int, str] = {}
    with pdfplumber.open(file_path) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = _clean_pdf_text(page.extract_text() or "")
            table_text = _clean_pdf_text(_pdfplumber_table_text(page))
            merged = _merge_texts(text, table_text)
            if _looks_extracted(merged):
                pages[idx] = merged
    return pages


def _extract_with_pymupdf(file_path: str) -> dict[int, str]:
    try:
        import fitz
    except ImportError:
        return {}

    pages: dict[int, str] = {}
    with fitz.open(file_path) as pdf:
        for idx, page in enumerate(pdf, start=1):
            text = _clean_pdf_text(page.get_text("text") or "")
            if _looks_extracted(text):
                pages[idx] = text
    return pages


@lru_cache(maxsize=1)
def _easyocr_reader():
    try:
        import easyocr
    except ImportError:
        return None
    return easyocr.Reader(["ko", "en"], gpu=False)


def _extract_page_with_easyocr(file_path: str, page_no: int) -> str:
    reader = _easyocr_reader()
    if reader is None:
        return ""
    try:
        import fitz
    except ImportError:
        return ""

    with fitz.open(file_path) as pdf:
        if page_no < 1 or page_no > len(pdf):
            return ""
        page = pdf[page_no - 1]
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as temp:
            temp_path = temp.name
        try:
            pix.save(temp_path)
            result = reader.readtext(temp_path, detail=0, paragraph=True)
        finally:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except Exception:
                pass
    return _clean_pdf_text(" ".join(str(item) for item in result))


def _pdf_page_count(file_path: str) -> int:
    try:
        import fitz

        with fitz.open(file_path) as pdf:
            return len(pdf)
    except Exception:
        try:
            import pdfplumber

            with pdfplumber.open(file_path) as pdf:
                return len(pdf.pages)
        except Exception:
            return 0


def extract_pdf_text(file_path: str) -> list[tuple[int, str]]:
    """Extract PDF text with a three-stage hybrid parser.

    1. PyMuPDF: fast general text extraction for every page.
    2. pdfplumber: table-aware extraction; merged when it adds useful content.
    3. EasyOCR: optional image OCR fallback only for pages with poor/no text.
    """
    pymupdf_pages = _extract_with_pymupdf(file_path)
    pdfplumber_pages = _extract_with_pdfplumber(file_path)
    page_count = max(_pdf_page_count(file_path), *(pymupdf_pages.keys() or [0]), *(pdfplumber_pages.keys() or [0]))

    pages: list[tuple[int, str]] = []
    for page_no in range(1, page_count + 1):
        pymupdf_text = pymupdf_pages.get(page_no, "")
        pdfplumber_text = pdfplumber_pages.get(page_no, "")
        text = _merge_texts(pymupdf_text, pdfplumber_text)
        if not _looks_extracted(text):
            text = _extract_page_with_easyocr(file_path, page_no)
        text = _clean_pdf_text(text)
        if _looks_extracted(text):
            pages.append((page_no, text))

    if not pages:
        name = Path(file_path).name
        pages.append((1, f"{name}: PDF 텍스트를 추출하지 못했습니다. EasyOCR 설치 또는 스캔 품질 확인이 필요합니다."))
    return pages


def chunk_pages(pages: list[tuple[int, str]], chunk_size: int = 800, chunk_overlap: int = 100) -> list[dict]:
    if chunk_size <= 0:
        raise ValueError("chunk_size는 1 이상이어야 합니다.")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap은 0 이상이어야 합니다.")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap은 chunk_size보다 작아야 합니다.")

    chunks: list[dict] = []
    chunk_no = 1
    step = chunk_size - chunk_overlap
    for page_no, text in pages:
        text = _clean_pdf_text(text)
        if not _looks_extracted(text):
            continue
        start = 0
        while start < len(text):
            piece = text[start : start + chunk_size]
            chunks.append({"chunk_no": chunk_no, "page_no": page_no, "chunk_text": piece, "section_title": f"Page {page_no}"})
            chunk_no += 1
            start += step
    return chunks
