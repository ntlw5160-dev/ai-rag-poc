from pathlib import Path


def extract_pdf_text(file_path: str) -> list[tuple[int, str]]:
    try:
        import pdfplumber
    except ImportError:
        return [(1, Path(file_path).name + " (pdfplumber 미설치 - 텍스트 추출 생략)")]

    pages: list[tuple[int, str]] = []
    with pdfplumber.open(file_path) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append((idx, text))
    if not pages:
        pages.append((1, "추출된 텍스트가 없습니다."))
    return pages


def chunk_pages(pages: list[tuple[int, str]], chunk_size: int = 800) -> list[dict]:
    chunks: list[dict] = []
    chunk_no = 1
    for page_no, text in pages:
        start = 0
        while start < len(text):
            piece = text[start : start + chunk_size]
            chunks.append({"chunk_no": chunk_no, "page_no": page_no, "chunk_text": piece, "section_title": f"Page {page_no}"})
            chunk_no += 1
            start += chunk_size
    return chunks
