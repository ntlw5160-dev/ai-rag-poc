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
            text = text.replace("\x00", "")
            if text:
                pages.append((idx, text))
    if not pages:
        pages.append((1, "추출된 텍스트가 없습니다."))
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
        text = text.replace("\x00", "")
        start = 0
        while start < len(text):
            piece = text[start : start + chunk_size]
            chunks.append({"chunk_no": chunk_no, "page_no": page_no, "chunk_text": piece, "section_title": f"Page {page_no}"})
            chunk_no += 1
            start += step
    return chunks
