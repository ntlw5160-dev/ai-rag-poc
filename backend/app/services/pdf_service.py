from pathlib import Path
import re


_BAD_TEXT_MARKERS = {"\ufffd", "�"}


def _clean_pdf_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\x00", " ")).strip()


def _looks_extracted(text: str) -> bool:
    cleaned = _clean_pdf_text(text)
    if len(cleaned) < 8:
        return False
    suspicious = sum(cleaned.count(marker) for marker in _BAD_TEXT_MARKERS)
    meaningful = sum(1 for char in cleaned if char.isalnum() or "가" <= char <= "힣")
    punctuation_noise = sum(1 for char in cleaned if char in ".·•…-_=|[](){}")
    if suspicious >= 3:
        return False
    if meaningful < max(6, len(cleaned) * 0.25):
        return False
    if punctuation_noise > meaningful * 2 and meaningful < 30:
        return False
    return True


def _extract_with_pdfplumber(file_path: str) -> list[tuple[int, str]]:
    try:
        import pdfplumber
    except ImportError:
        return []

    pages: list[tuple[int, str]] = []
    try:
        with pdfplumber.open(file_path) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                text = _clean_pdf_text(page.extract_text() or "")
                if _looks_extracted(text):
                    pages.append((idx, text))
    except Exception:
        return []
    return pages


def _extract_with_pymupdf(file_path: str) -> list[tuple[int, str]]:
    try:
        import fitz
    except ImportError:
        return []

    pages: list[tuple[int, str]] = []
    try:
        with fitz.open(file_path) as pdf:
            for idx, page in enumerate(pdf, start=1):
                text = _clean_pdf_text(page.get_text("text") or "")
                if _looks_extracted(text):
                    pages.append((idx, text))
    except Exception:
        return []
    return pages


def extract_pdf_text(file_path: str) -> list[tuple[int, str]]:
    pdfplumber_pages = _extract_with_pdfplumber(file_path)
    pymupdf_pages = _extract_with_pymupdf(file_path)

    if not pymupdf_pages:
        pages = pdfplumber_pages
    elif not pdfplumber_pages:
        pages = pymupdf_pages
    else:
        pymupdf_by_page = dict(pymupdf_pages)
        pages = []
        for page_no, pdfplumber_text in pdfplumber_pages:
            pymupdf_text = pymupdf_by_page.get(page_no, "")
            text = pymupdf_text if len(pymupdf_text) > len(pdfplumber_text) * 1.2 else pdfplumber_text
            pages.append((page_no, text))
        existing = {page_no for page_no, _ in pages}
        pages.extend((page_no, text) for page_no, text in pymupdf_pages if page_no not in existing)
        pages.sort(key=lambda item: item[0])

    if not pages:
        name = Path(file_path).name
        pages.append((1, f"{name}: 문서 텍스트를 추출하지 못했습니다. OCR 처리가 필요한 문서일 수 있습니다."))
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
