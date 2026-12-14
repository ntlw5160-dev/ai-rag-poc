import json
import re
import time
from pathlib import Path
from collections import defaultdict

from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions

# ============================================================
# 1. 경로 설정
# ============================================================
INPUT_DIR = Path(r"C:\rag_backend_docling\test_pdfs")
OUTPUT_DIR = Path(r"C:\rag_backend_docling\outputs_batch")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# 2. 어제 발견한 파싱 후처리 함수 (식별자 복구 + 무헤더 표 정리)
# ============================================================
def postprocess_markdown(text: str) -> str:
    """
    Docling 추출 Markdown에서 식별자(_, -) 주변의 줄바꿈/공백 깨짐을 복구합니다.
    예: OLLAMA \_ KEEP \_ ALIVE -> OLLAMA_KEEP_ALIVE
        RAG-FastAPI- 8000 -> RAG-FastAPI-8000
    """
    # 1) 이스케이프된 밑줄(\_) 또는 밑줄 주변 공백/줄바꿈 결합 (반복 적용으로 연속 밑줄 처리)
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"([A-Za-z0-9])\s*\\?_\s*([A-Za-z0-9])", r"\1_\2", text)

    # 2) 영문/숫자 식별자 하이픈(-) 뒤 불필요한 공백/줄바꿈 제거 (목록 기호 '- '는 건드리지 않음)
    text = re.sub(r"([A-Za-z0-9])-+\s+([A-Za-z0-9])", r"\1-\2", text)

    # 3) CLI 옵션 (--shutdown 등) 중간 줄바꿈 복구
    text = re.sub(r"(--)\s+([a-zA-Z0-9])", r"\1\2", text)
    return text


def is_default_int_header(columns) -> bool:
    """표 컬럼명이 0, 1, 2... 형태의 자동 부여 정수 인덱스인지 확인합니다."""
    try:
        return list(columns) == list(range(len(columns))) or [str(c) for c in columns] == [
            str(i) for i in range(len(columns))
        ]
    except Exception:
        return False


def summarize_page_chars(doc) -> dict:
    """페이지별 추출 글자 수를 집계해 OCR 누락(EMPTY_TEXT) 후보를 확인합니다."""
    page_chars = defaultdict(int)
    total_pages = len(doc.pages) if hasattr(doc, "pages") and doc.pages else 0

    for item in getattr(doc, "texts", []):
        txt = (getattr(item, "text", "") or "").strip()
        provs = getattr(item, "prov", []) or []
        if provs:
            pno = getattr(provs[0], "page_no", 1)
            page_chars[pno] += len(txt)

    # 표 셀 텍스트도 페이지 문자 수에 포함
    for tbl in getattr(doc, "tables", []):
        provs = getattr(tbl, "prov", []) or []
        pno = getattr(provs[0], "page_no", 1) if provs else 1
        data = getattr(tbl, "data", None)
        if data and hasattr(data, "table_cells"):
            for cell in data.table_cells:
                page_chars[pno] += len((getattr(cell, "text", "") or "").strip())

    result = {}
    for p in range(1, max(total_pages, max(page_chars.keys(), default=0)) + 1):
        result[p] = page_chars.get(p, 0)
    return result


# ============================================================
# 3. 일괄 변환 실행
# ============================================================
def main():
    pdf_files = sorted(INPUT_DIR.glob("*.pdf"))
    if not pdf_files:
        print(f"[오류] {INPUT_DIR} 폴더에 PDF 파일이 없습니다.")
        return

    print(f"[1/3] 총 {len(pdf_files)}개 PDF 발견 → Docling GPU 엔진 초기화 중...")
    pipeline_options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=True,
    )
    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
        }
    )

    summary_list = []
    total_start = time.perf_counter()

    print("[2/3] 일괄 파싱 시작...\n")
    for idx, pdf_path in enumerate(pdf_files, start=1):
        t0 = time.perf_counter()
        stem = pdf_path.stem
        doc_out_dir = OUTPUT_DIR / stem
        doc_out_dir.mkdir(parents=True, exist_ok=True)

        print(f"  ({idx}/{len(pdf_files)}) 처리 중: {pdf_path.name}")
        try:
            conv_result = converter.convert(pdf_path)
            doc = conv_result.document

            # (1) Markdown 저장 (식별자 복구 후처리 적용)
            raw_md = doc.export_to_markdown()
            clean_md = postprocess_markdown(raw_md)
            md_path = doc_out_dir / f"{stem}_docling.md"
            md_path.write_text(clean_md, encoding="utf-8")

            # (2) JSON 구조 저장 (체크리스트 1행 필수 산출물)
            doc_dict = doc.export_to_dict()
            json_path = doc_out_dir / f"{stem}_docling.json"
            json_path.write_text(
                json.dumps(doc_dict, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # (3) 표 CSV 저장 (utf-8-sig BOM 적용 + 무헤더 표 정리)
            table_count = 0
            for t_idx, table in enumerate(doc.tables, start=1):
                try:
                    df = table.export_to_dataframe(doc=doc)
                except TypeError:
                    df = table.export_to_dataframe()

                csv_path = doc_out_dir / f"table_{t_idx:02d}.csv"
                write_header = not is_default_int_header(df.columns)
                df.to_csv(csv_path, index=False, header=write_header, encoding="utf-8-sig")
                table_count += 1

            # (4) 페이지별 글자 수 및 EMPTY_TEXT 후보 점검
            page_chars = summarize_page_chars(doc)
            empty_pages = [p for p, cnt in page_chars.items() if cnt < 10]
            elapsed = round(time.perf_counter() - t0, 2)

            info = {
                "file_name": pdf_path.name,
                "status": "SUCCESS",
                "pages": len(page_chars),
                "tables": table_count,
                "elapsed_sec": elapsed,
                "page_chars": page_chars,
                "empty_text_warning_pages": empty_pages,
            }
            summary_list.append(info)

            warn_msg = f" | ⚠️ 빈 페이지 경고: {empty_pages}" if empty_pages else ""
            print(
                f"      ✅ 완료 ({elapsed}초) | {len(page_chars)}쪽 | 표 {table_count}개 | "
                f"페이지별 글자수={dict(page_chars)}{warn_msg}"
            )

        except Exception as e:
            elapsed = round(time.perf_counter() - t0, 2)
            summary_list.append(
                {
                    "file_name": pdf_path.name,
                    "status": "FAILED",
                    "elapsed_sec": elapsed,
                    "error": str(e),
                }
            )
            print(f"      ❌ 실패 ({elapsed}초): {e}")

    total_elapsed = round(time.perf_counter() - total_start, 2)
    summary_path = OUTPUT_DIR / "batch_summary.json"
    summary_path.write_text(
        json.dumps(summary_list, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n[3/3] 일괄 변환 종료 (총 소요: {total_elapsed}초)")
    print(f"      결과 폴더: {OUTPUT_DIR}")
    print(f"      요약 리포트: {summary_path}")


if __name__ == "__main__":
    main()