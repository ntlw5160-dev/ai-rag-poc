
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import psycopg2
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pgvector.psycopg2 import register_vector
from psycopg2.extras import Json, RealDictCursor

load_dotenv()

# ============================================================
# 환경변수 로드 (.env 기준)
# ============================================================
DB_HOST = os.getenv("DB_HOST", "10.11.11.13")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "ragpass1234")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3:latest")
PARSER_TYPE = os.getenv("PARSER_TYPE", "DOCLING")

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB 제한
TABLE_MAX_CHARS = 3000
SECTION_LABELS = {"section_header", "title"}

# 8GB VRAM 보호용 전역 GPU Lock 및 Docling 변환기 캐시
GPU_LOCK = threading.Lock()
_CONVERTER_LOCK = threading.Lock()
_DOCLING_CONVERTER: Optional[DocumentConverter] = None

app = FastAPI(
    title="AI 문서전처리 파이프라인 API (1차: Docling)",
    version="1.1.0",
    description="노트북 2(GPU) FastAPI 백엔드 — 헬스체크, 문서 등록, Docling 전처리 분석 실행·조회 API",
)


def get_db_conn(with_vector: bool = False):
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=5,
    )
    if with_vector:
        register_vector(conn)
    return conn


def get_docling_converter() -> DocumentConverter:
    """Docling GPU + 한국어 EasyOCR 엔진을 최초 1회 초기화하여 재사용합니다."""
    global _DOCLING_CONVERTER
    with _CONVERTER_LOCK:
        if _DOCLING_CONVERTER is None:
            ocr_options = EasyOcrOptions(lang=["ko", "en"], confidence_threshold=0.35)
            pipeline_options = PdfPipelineOptions(
                do_ocr=True,
                do_table_structure=True,
                ocr_options=ocr_options,
            )
            _DOCLING_CONVERTER = DocumentConverter(
                format_options={
                    InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
                }
            )
        return _DOCLING_CONVERTER


def extract_pdf_page_count(pdf_bytes: bytes) -> int:
    """PDF 바이트에서 총 페이지 수를 추출합니다."""
    try:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(pdf_bytes)
        count = len(pdf)
        pdf.close()
        return max(count, 1)
    except Exception:
        pass

    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        return max(len(reader.pages), 1)
    except Exception:
        matches = re.findall(rb"/Type\s*/Page\b", pdf_bytes)
        return max(len(matches), 1)


# ============================================================
# 파싱 후처리 · OCR 경고 감지 · 범용 청킹 · 임베딩 유틸리티
# ============================================================
def clean_identifier_spacing(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"([A-Za-z0-9])\s*\\?_\s*([A-Za-z0-9])", r"\1_\2", text)
    text = re.sub(r"([A-Za-z0-9])-+\s+([A-Za-z0-9])", r"\1-\2", text)
    text = re.sub(r"(--)\s+([a-zA-Z0-9])", r"\1\2", text)
    return text


def is_meaningful_text(text: str) -> bool:
    return len(re.findall(r"[가-힣A-Za-z0-9]", text)) >= 2


def label_of(item) -> str:
    lbl = getattr(item, "label", "")
    return str(getattr(lbl, "value", lbl)).lower()


def analyze_pages_and_ocr(doc) -> tuple[dict, set[int], list[dict]]:
    """페이지별 추출 글자 수, 그림(스캔) 포함 페이지, OCR 경고 페이지를 분석합니다."""
    page_chars = defaultdict(int)
    picture_pages = set()
    total_pages = len(doc.pages) if hasattr(doc, "pages") and doc.pages else 0

    for item in getattr(doc, "texts", []):
        txt = (getattr(item, "text", "") or "").strip()
        provs = getattr(item, "prov", []) or []
        if provs:
            pno = getattr(provs[0], "page_no", 1)
            page_chars[pno] += len(txt)

    for tbl in getattr(doc, "tables", []):
        provs = getattr(tbl, "prov", []) or []
        pno = getattr(provs[0], "page_no", 1) if provs else 1
        data = getattr(tbl, "data", None)
        if data and hasattr(data, "table_cells"):
            for cell in data.table_cells:
                page_chars[pno] += len((getattr(cell, "text", "") or "").strip())

    for pic in getattr(doc, "pictures", []):
        provs = getattr(pic, "prov", []) or []
        for pr in provs:
            picture_pages.add(getattr(pr, "page_no", 1))

    max_p = max(total_pages, max(page_chars.keys(), default=0), max(picture_pages, default=0))
    char_map = {p: page_chars.get(p, 0) for p in range(1, max_p + 1)}

    warning_pages = []
    for p, cnt in char_map.items():
        if cnt < 15:
            warning_pages.append({"page_no": p, "reason": "EMPTY_TEXT", "chars": cnt})
        elif p in picture_pages and cnt < 80:
            warning_pages.append({"page_no": p, "reason": "LOW_OCR_TEXT", "chars": cnt})

    return char_map, picture_pages, warning_pages


def split_long_text(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    parts, start = [], 0
    step = max(size - overlap, 1)
    while start < len(text):
        parts.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += step
    return parts


def split_markdown_table(md: str, max_chars: int) -> list[str]:
    if len(md) <= max_chars:
        return [md]
    lines = md.splitlines()
    header, rows = lines[:2], lines[2:]
    pieces, cur = [], []
    cur_len = sum(len(h) + 1 for h in header)
    for row in rows:
        if cur and cur_len + len(row) + 1 > max_chars:
            pieces.append("\n".join(header + cur))
            cur, cur_len = [], sum(len(h) + 1 for h in header)
        cur.append(row)
        cur_len += len(row) + 1
    if cur:
        pieces.append("\n".join(header + cur))
    return pieces


def extract_blocks(doc, picture_pages: set[int]) -> list[dict]:
    blocks = []
    cur_section = "개요"

    for item, _level in doc.iterate_items():
        label = label_of(item)
        provs = getattr(item, "prov", []) or []
        page_no = getattr(provs[0], "page_no", 1) if provs else 1

        if label in ("page_header", "page_footer"):
            continue
        if label in SECTION_LABELS:
            sec_txt = clean_identifier_spacing((getattr(item, "text", "") or "").strip())
            if is_meaningful_text(sec_txt):
                cur_section = sec_txt[:250]
                blocks.append(
                    {
                        "page_no": page_no,
                        "section_title": cur_section,
                        "element_type": "OCR" if page_no in picture_pages else "TEXT",
                        "text": f"## {sec_txt}",
                        "is_table": False,
                    }
                )
        elif label == "table":
            try:
                md_tbl = item.export_to_markdown(doc=doc).strip()
            except TypeError:
                md_tbl = item.export_to_markdown().strip()
            md_tbl = clean_identifier_spacing(md_tbl)
            if is_meaningful_text(md_tbl):
                blocks.append(
                    {
                        "page_no": page_no,
                        "section_title": cur_section,
                        "element_type": "TABLE",
                        "text": md_tbl,
                        "is_table": True,
                    }
                )
        else:
            txt = clean_identifier_spacing((getattr(item, "text", "") or "").strip())
            if is_meaningful_text(txt):
                blocks.append(
                    {
                        "page_no": page_no,
                        "section_title": cur_section,
                        "element_type": "OCR" if page_no in picture_pages else "TEXT",
                        "text": txt,
                        "is_table": False,
                    }
                )
    return blocks


def chunk_blocks(
    blocks: list[dict],
    warning_page_nos: set[int],
    chunk_strategy: str = "BY_TITLE",
    chunk_size: int = 1000,
    chunk_overlap: int = 150,
) -> list[dict]:
    chunks = []
    buf_texts: list[str] = []
    buf_len = 0
    buf_page = 1
    buf_sec = "개요"
    buf_type = "TEXT"
    buf_is_tail_only = False
    split_on_title = chunk_strategy in ("BY_TITLE", "AUTO")

    def emit(content: str, page: int, sec: str, etype: str):
        if is_meaningful_text(content):
            chunks.append(
                {
                    "content": content,
                    "page_no": page,
                    "section_title": sec,
                    "element_type": etype,
                    "is_ocr_warning": page in warning_page_nos,
                }
            )

    def flush(keep_overlap: bool):
        nonlocal buf_texts, buf_len, buf_is_tail_only
        if buf_texts and not buf_is_tail_only:
            merged = "\n".join(buf_texts).strip()
            emit(merged, buf_page, buf_sec, buf_type)
            if keep_overlap and chunk_overlap > 0 and len(merged) > chunk_overlap:
                tail = merged[-chunk_overlap:]
                buf_texts, buf_len, buf_is_tail_only = [tail], len(tail), True
                return
        buf_texts, buf_len, buf_is_tail_only = [], 0, False

    for blk in blocks:
        if blk["is_table"]:
            flush(keep_overlap=False)
            for piece in split_markdown_table(blk["text"], TABLE_MAX_CHARS):
                emit(f"[{blk['section_title']}]\n{piece}", blk["page_no"], blk["section_title"], "TABLE")
            continue

        if split_on_title and buf_texts and blk["section_title"] != buf_sec:
            flush(keep_overlap=False)

        for piece in split_long_text(blk["text"], chunk_size, chunk_overlap):
            if buf_texts and buf_len + len(piece) > chunk_size:
                flush(keep_overlap=True)

            if not buf_texts:
                buf_page = blk["page_no"]
                buf_sec = blk["section_title"]
                buf_type = blk["element_type"]
            elif buf_is_tail_only:
                buf_page = blk["page_no"]
                buf_type = blk["element_type"]

            buf_texts.append(piece)
            buf_len += len(piece) + 1
            buf_is_tail_only = False

    flush(keep_overlap=False)

    if not chunks:
        chunks.append(
            {
                "content": "(추출 가능한 본문 텍스트가 없는 문서입니다.)",
                "page_no": 1,
                "section_title": "전체",
                "element_type": "OCR",
                "is_ocr_warning": True,
            }
        )
    return chunks


def get_embedding(text: str, retries: int = 3) -> np.ndarray:
    """Ollama bge-m3:latest API를 호출해 1024차원 임베딩 벡터를 생성합니다."""
    payload = json.dumps(
        {
            "model": EMBEDDING_MODEL,
            "prompt": text,
            "keep_alive": "5m",
        }
    ).encode("utf-8")

    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                f"{OLLAMA_BASE_URL}/api/embeddings",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            emb = data.get("embedding")
            if not emb or len(emb) != 1024:
                raise ValueError(f"비정상 임베딩 차원 반환: {len(emb) if emb else 0}")
            return np.array(emb, dtype=np.float32)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            last_err = RuntimeError(f"Ollama HTTP {e.code}: {body}")
        except Exception as e:
            last_err = e
        if attempt < retries:
            time.sleep(2)
    raise last_err


def release_ollama_vram():
    """8GB VRAM 보호를 위해 작업 종료 시 임베딩 모델 VRAM을 즉시 반납합니다."""
    try:
        payload = json.dumps({"model": EMBEDDING_MODEL, "prompt": "", "keep_alive": 0}).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/embeddings",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:
        pass


def run_analysis_pipeline(
    job_id: int,
    document_id: int,
    pdf_path: str,
    is_temp_file: bool,
    chunk_strategy: str,
    chunk_size: int,
    chunk_overlap: int,
):
    """백그라운드 워커: GPU Lock 획득 후 파싱 -> 청킹 -> 임베딩 -> DB 저장을 순차 실행합니다."""
    conn = None
    try:
        with GPU_LOCK:
            conn = get_db_conn(with_vector=True)

            # 1) PARSING 단계 시작
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE analysis_jobs
                    SET status='PROCESSING', current_step='PARSING', progress_pct=15, started_at=NOW()
                    WHERE job_id=%s;
                    """,
                    (job_id,),
                )
            conn.commit()

            converter = get_docling_converter()
            conv_result = converter.convert(Path(pdf_path))
            doc = conv_result.document
            page_chars, picture_pages, warning_pages = analyze_pages_and_ocr(doc)
            warning_page_nos = {w["page_no"] for w in warning_pages}
            total_pages = max(len(page_chars), 1)

            # 2) CHUNKING 단계
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE analysis_jobs
                    SET current_step='CHUNKING', progress_pct=45,
                        processed_pages=%s, total_pages=%s
                    WHERE job_id=%s;
                    """,
                    (total_pages, total_pages, job_id),
                )
            conn.commit()

            blocks = extract_blocks(doc, picture_pages)
            chunks = chunk_blocks(
                blocks,
                warning_page_nos=warning_page_nos,
                chunk_strategy=chunk_strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )

            # 3) EMBEDDING 단계 (bge-m3 1024차원)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE analysis_jobs SET current_step='EMBEDDING', progress_pct=70 WHERE job_id=%s;",
                    (job_id,),
                )
            conn.commit()

            embeddings = [get_embedding(ch["content"]) for ch in chunks]

            # 4) SAVING 단계 (단일 트랜잭션 버전 저장)
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "UPDATE analysis_jobs SET current_step='SAVING', progress_pct=90 WHERE job_id=%s;",
                    (job_id,),
                )
                cur.execute(
                    """
                    SELECT COALESCE(MAX(result_version), 0) + 1 AS next_ver
                    FROM analysis_results
                    WHERE document_id = %s AND parser_type = %s;
                    """,
                    (document_id, PARSER_TYPE),
                )
                next_ver = cur.fetchone()["next_ver"]

                cur.execute(
                    """
                    INSERT INTO analysis_results (
                        document_id, job_id, result_version, parser_type,
                        embedding_model, chunk_count, ocr_page_count, ocr_warning_pages
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING result_id;
                    """,
                    (
                        document_id,
                        job_id,
                        next_ver,
                        PARSER_TYPE,
                        EMBEDDING_MODEL,
                        len(chunks),
                        len(picture_pages),
                        Json(warning_pages) if warning_pages else None,
                    ),
                )
                result_id = cur.fetchone()["result_id"]

                for idx, (ch, emb) in enumerate(zip(chunks, embeddings)):
                    cur.execute(
                        """
                        INSERT INTO document_chunks (
                            result_id, chunk_index, content, page_no, section_title,
                            element_type, ocr_confidence, is_ocr_warning, embedding
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                        """,
                        (
                            result_id,
                            idx,
                            ch["content"],
                            ch["page_no"],
                            ch["section_title"],
                            ch["element_type"],
                            None,
                            ch["is_ocr_warning"],
                            emb,
                        ),
                    )

                cur.execute(
                    """
                    UPDATE analysis_jobs
                    SET status='COMPLETED', current_step='SAVING', progress_pct=100, finished_at=NOW()
                    WHERE job_id=%s;
                    """,
                    (job_id,),
                )
                cur.execute(
                    "UPDATE documents SET doc_status='ANALYZED' WHERE document_id=%s;",
                    (document_id,),
                )
            conn.commit()

    except Exception as e:
        if conn is not None:
            conn.rollback()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE analysis_jobs SET status='FAILED', finished_at=NOW() WHERE job_id=%s;",
                        (job_id,),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
        print(f"[분석 실패] job_id={job_id}: {type(e).__name__}: {e}")
    finally:
        if conn is not None:
            conn.close()
        release_ollama_vram()
        if is_temp_file and pdf_path and os.path.exists(pdf_path):
            try:
                os.remove(pdf_path)
            except Exception:
                pass


# ============================================================
# 1. 헬스체크 API (FastAPI + Ollama + PostgreSQL 상태 점검)
# ============================================================
@app.get("/health", tags=["시스템"])
def health_check():
    ollama_status = "error"
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags")
        with urllib.request.urlopen(req, timeout=2) as resp:
            if resp.status == 200:
                ollama_status = "ok"
    except Exception as e:
        ollama_status = f"error: {e}"

    db_status = "error"
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                db_status = "ok"
    except Exception as e:
        db_status = f"error: {e}"

    overall = "ok" if (ollama_status == "ok" and db_status == "ok") else "degraded"
    return {
        "status": overall,
        "parser_type": PARSER_TYPE,
        "services": {
            "fastapi": "ok",
            "ollama": ollama_status,
            "postgres": db_status,
        },
    }


# ============================================================
# 2. 문서 등록 및 목록 조회 API (SHA-256 중복 차단)
# ============================================================
@app.post("/api/v1/documents", status_code=status.HTTP_201_CREATED, tags=["문서 관리"])
async def register_document(
    file: UploadFile = File(..., description="업로드할 PDF 파일 (50MB 이하)"),
    uploaded_by: int = Form(1, description="업로더 user_id (기본값 1: admin1)"),
    storage_path: Optional[str] = Form(None, description="노트북 3 저장 경로 (미입력 시 자동 생성)"),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="확장자가 .pdf인 파일만 등록할 수 있습니다.",
        )

    content = await file.read()
    file_size = len(content)

    if file_size == 0 or file_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="50MB 이하의 정상 PDF 파일만 업로드할 수 있습니다.",
        )
    if not content.startswith(b"%PDF"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="손상되었거나 올바른 PDF 형식(%PDF)이 아닙니다.",
        )

    file_hash = hashlib.sha256(content).hexdigest()
    page_count = extract_pdf_page_count(content)
    final_path = storage_path or f"C:\\rag_uploads\\{uuid.uuid4()}.pdf"

    try:
        with get_db_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT document_id, file_name, uploaded_at FROM documents WHERE file_hash = %s;",
                    (file_hash,),
                )
                dup = cur.fetchone()
                if dup:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "message": "이미 등록된 동일한 문서입니다 (SHA-256 해시 일치).",
                            "existing_document_id": dup["document_id"],
                            "existing_file_name": dup["file_name"],
                        },
                    )

                cur.execute(
                    """
                    INSERT INTO documents (
                        file_name, file_path, file_size_bytes,
                        file_hash, page_count, doc_status, uploaded_by
                    )
                    VALUES (%s, %s, %s, %s, %s, 'UPLOADED', %s)
                    RETURNING document_id, file_name, file_path, file_size_bytes,
                              file_hash, page_count, doc_status, uploaded_by, uploaded_at;
                    """,
                    (file.filename, final_path, file_size, file_hash, page_count, uploaded_by),
                )
                created = dict(cur.fetchone())
                conn.commit()
                return {
                    "message": f"문서 등록 완료 (총 {page_count}쪽)",
                    "document": created,
                }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"DB 등록 중 오류 발생: {e}",
        )


@app.get("/api/v1/documents", tags=["문서 관리"])
def list_documents():
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT d.document_id, d.file_name, d.page_count, d.file_size_bytes,
                       d.file_hash, d.doc_status, u.user_name AS uploader_name, d.uploaded_at
                FROM documents d
                JOIN users u ON d.uploaded_by = u.user_id
                ORDER BY d.uploaded_at DESC;
                """
            )
            rows = [dict(r) for r in cur.fetchall()]
            return {"total": len(rows), "documents": rows}


# ============================================================
# 3. 전처리 분석 실행 및 진행률 조회 API (POST/GET /api/v1/jobs)
# ============================================================
@app.post("/api/v1/jobs", status_code=status.HTTP_202_ACCEPTED, tags=["전처리 분석"])
async def create_analysis_job(
    background_tasks: BackgroundTasks,
    document_id: int = Form(..., description="분석할 문서 ID"),
    file: Optional[UploadFile] = File(None, description="분석할 PDF 파일 (선택: 미첨부 시 서버 경로 탐색)"),
    chunk_strategy: str = Form("BY_TITLE", description="청킹 전략 (AUTO / BY_TITLE / FIXED_SIZE)"),
    chunk_size: int = Form(1000, description="청크 최대 글자 수 (기본 1000)"),
    chunk_overlap: int = Form(150, description="청크 오버랩 글자 수 (기본 150)"),
    requested_by: int = Form(1, description="요청자 user_id (기본값 1: admin1)"),
):
    if chunk_strategy not in ("AUTO", "BY_TITLE", "FIXED_SIZE"):
        raise HTTPException(status_code=400, detail="chunk_strategy는 AUTO, BY_TITLE, FIXED_SIZE 중 하나여야 합니다.")
    if chunk_size < 100 or chunk_size > 8000:
        raise HTTPException(status_code=400, detail="chunk_size는 100~8000 사이여야 합니다.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise HTTPException(status_code=400, detail="chunk_overlap은 0 이상이며 chunk_size보다 작아야 합니다.")

    temp_pdf_path: Optional[str] = None
    is_temp = False

    if file is not None and file.filename:
        content = await file.read()
        if not content.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="올바른 PDF 파일(%PDF)이 아닙니다.")
        fd, tmp_path = tempfile.mkstemp(prefix="rag_job_", suffix=".pdf")
        os.close(fd)
        with open(tmp_path, "wb") as f:
            f.write(content)
        temp_pdf_path = tmp_path
        is_temp = True

    try:
        with get_db_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT document_id, file_name, file_path, page_count FROM documents WHERE document_id=%s;",
                    (document_id,),
                )
                doc_row = cur.fetchone()
                if not doc_row:
                    raise HTTPException(status_code=404, detail=f"document_id={document_id} 문서를 찾을 수 없습니다.")

                cur.execute(
                    """
                    SELECT job_id, status FROM analysis_jobs
                    WHERE document_id=%s AND parser_type=%s AND status IN ('QUEUED', 'PROCESSING');
                    """,
                    (document_id, PARSER_TYPE),
                )
                active_job = cur.fetchone()
                if active_job:
                    raise HTTPException(
                        status_code=409,
                        detail=f"이미 진행 중인 분석 작업(job_id={active_job['job_id']})이 있습니다.",
                    )

                if temp_pdf_path is None:
                    candidates = [
                        doc_row["file_path"],
                        str(Path(r"C:\rag_backend_docling\test_pdfs") / doc_row["file_name"]),
                    ]
                    found = next((p for p in candidates if p and os.path.exists(p)), None)
                    if not found:
                        raise HTTPException(
                            status_code=400,
                            detail="분석할 PDF 파일을 찾을 수 없습니다. Swagger 테스트 시 file 항목에 PDF를 첨부해 주세요.",
                        )
                    temp_pdf_path = found

                cur.execute(
                    """
                    INSERT INTO analysis_jobs (
                        document_id, parser_type, chunk_strategy, chunk_size, chunk_overlap,
                        status, current_step, progress_pct, processed_pages, total_pages, requested_by
                    )
                    VALUES (%s, %s, %s, %s, %s, 'QUEUED', 'PARSING', 0, 0, %s, %s)
                    RETURNING job_id, document_id, parser_type, status, current_step, progress_pct, requested_at;
                    """,
                    (
                        document_id,
                        PARSER_TYPE,
                        chunk_strategy,
                        chunk_size,
                        chunk_overlap,
                        doc_row["page_count"],
                        requested_by,
                    ),
                )
                job = dict(cur.fetchone())
                conn.commit()

        background_tasks.add_task(
            run_analysis_pipeline,
            job["job_id"],
            document_id,
            temp_pdf_path,
            is_temp,
            chunk_strategy,
            chunk_size,
            chunk_overlap,
        )
        return {
            "message": "문서 전처리 분석 작업이 접수되었습니다.",
            "job": job,
        }
    except Exception:
        if is_temp and temp_pdf_path and os.path.exists(temp_pdf_path):
            try:
                os.remove(temp_pdf_path)
            except Exception:
                pass
        raise


@app.get("/api/v1/jobs", tags=["전처리 분석"])
def list_jobs(document_id: Optional[int] = Query(None, description="특정 문서 ID 필터")):
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if document_id is not None:
                cur.execute(
                    """
                    SELECT j.*, d.file_name
                    FROM analysis_jobs j
                    JOIN documents d ON j.document_id = d.document_id
                    WHERE j.document_id = %s
                    ORDER BY j.job_id DESC;
                    """,
                    (document_id,),
                )
            else:
                cur.execute(
                    """
                    SELECT j.*, d.file_name
                    FROM analysis_jobs j
                    JOIN documents d ON j.document_id = d.document_id
                    ORDER BY j.job_id DESC LIMIT 50;
                    """
                )
            rows = [dict(r) for r in cur.fetchall()]
            return {"total": len(rows), "jobs": rows}


@app.get("/api/v1/jobs/{job_id}", tags=["전처리 분석"])
def get_job_status(job_id: int):
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT j.*, d.file_name
                FROM analysis_jobs j
                JOIN documents d ON j.document_id = d.document_id
                WHERE j.job_id = %s;
                """,
                (job_id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"job_id={job_id} 작업을 찾을 수 없습니다.")

            job = dict(row)
            elapsed_sec = 0.0
            if job.get("started_at"):
                end_time = job.get("finished_at") or datetime.now(timezone.utc)
                start_time = job["started_at"]
                if start_time.tzinfo is None:
                    start_time = start_time.replace(tzinfo=timezone.utc)
                if end_time.tzinfo is None:
                    end_time = end_time.replace(tzinfo=timezone.utc)
                elapsed_sec = round(max((end_time - start_time).total_seconds(), 0.0), 2)
            job["elapsed_sec"] = elapsed_sec
            return job


# ============================================================
# 4. 분석 결과 버전 · 청크 상세 · CSV/MD 내보내기 API
# ============================================================
@app.get("/api/v1/documents/{document_id}/results", tags=["분석 결과"])
def list_document_results(document_id: int):
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT r.result_id, r.document_id, d.file_name, r.job_id,
                       r.result_version, r.parser_type, r.embedding_model,
                       r.chunk_count, r.ocr_page_count, r.ocr_warning_pages,
                       j.chunk_strategy, j.chunk_size, j.chunk_overlap, r.created_at
                FROM analysis_results r
                JOIN documents d ON r.document_id = d.document_id
                LEFT JOIN analysis_jobs j ON r.job_id = j.job_id
                WHERE r.document_id = %s
                ORDER BY r.result_version DESC;
                """,
                (document_id,),
            )
            rows = [dict(r) for r in cur.fetchall()]
            return {"document_id": document_id, "total": len(rows), "results": rows}


@app.get("/api/v1/results/{result_id}/chunks", tags=["분석 결과"])
def list_result_chunks(
    result_id: int,
    element_type: Optional[str] = Query(None, description="요소 유형 필터 (TEXT / TABLE / OCR)"),
    ocr_warning_only: bool = Query(False, description="True면 OCR 경고 청크만 조회"),
):
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT result_id FROM analysis_results WHERE result_id=%s;", (result_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail=f"result_id={result_id} 결과를 찾을 수 없습니다.")

            sql = """
                SELECT chunk_id, result_id, chunk_index, page_no, section_title,
                       element_type, ocr_confidence, is_ocr_warning, content
                FROM document_chunks
                WHERE result_id = %s
            """
            params: list = [result_id]
            if element_type:
                sql += " AND element_type = %s"
                params.append(element_type.upper())
            if ocr_warning_only:
                sql += " AND is_ocr_warning = TRUE"
            sql += " ORDER BY chunk_index ASC;"

            cur.execute(sql, tuple(params))
            rows = [dict(r) for r in cur.fetchall()]
            return {"result_id": result_id, "total": len(rows), "chunks": rows}


@app.get("/api/v1/results/{result_id}/export", tags=["분석 결과"])
def export_result(
    result_id: int,
    fmt: str = Query("csv", description="내보내기 형식: csv (utf-8-sig) 또는 md"),
):
    fmt = fmt.lower()
    if fmt not in ("csv", "md"):
        raise HTTPException(status_code=400, detail="fmt 파라미터는 csv 또는 md만 지원합니다.")

    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT r.*, d.file_name, j.chunk_strategy, j.chunk_size, j.chunk_overlap
                FROM analysis_results r
                JOIN documents d ON r.document_id = d.document_id
                LEFT JOIN analysis_jobs j ON r.job_id = j.job_id
                WHERE r.result_id = %s;
                """,
                (result_id,),
            )
            meta = cur.fetchone()
            if not meta:
                raise HTTPException(status_code=404, detail=f"result_id={result_id} 결과를 찾을 수 없습니다.")

            cur.execute(
                """
                SELECT chunk_index, page_no, section_title, element_type,
                       ocr_confidence, is_ocr_warning, content
                FROM document_chunks
                WHERE result_id = %s
                ORDER BY chunk_index ASC;
                """,
                (result_id,),
            )
            chunks = cur.fetchall()

    stem = Path(meta["file_name"]).stem
    ver = meta["result_version"]
    parser_name = meta["parser_type"].lower()

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["chunk_index", "page_no", "section_title", "element_type", "is_ocr_warning", "content"])
        for ch in chunks:
            writer.writerow(
                [
                    ch["chunk_index"],
                    ch["page_no"],
                    ch["section_title"],
                    ch["element_type"],
                    ch["is_ocr_warning"],
                    ch["content"],
                ]
            )
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        filename = urllib.parse.quote(f"{stem}_{parser_name}_v{ver}.csv")
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8-sig",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    lines = [
        f"# 문서 전처리 분석 결과 보고서 ({meta['file_name']})",
        "",
        f"- **문서 ID / 결과 ID:** `{meta['document_id']}` / `{result_id}` (v{ver})",
        f"- **파서 / 임베딩 모델:** `{meta['parser_type']}` / `{meta['embedding_model']}`",
        f"- **청킹 설정:** `{meta.get('chunk_strategy')}` (size={meta.get('chunk_size')}, overlap={meta.get('chunk_overlap')})",
        f"- **총 청크 수 / OCR 페이지 수:** {meta['chunk_count']}개 / {meta['ocr_page_count']}쪽",
        f"- **OCR 경고 페이지:** `{meta['ocr_warning_pages'] or '없음'}`",
        "",
        "---",
        "",
    ]
    for ch in chunks:
        warn_tag = " ⚠️ [OCR 경고]" if ch["is_ocr_warning"] else ""
        lines.append(
            f"### 청크 #{ch['chunk_index']} (p.{ch['page_no']} · {ch['element_type']} · {ch['section_title']}{warn_tag})"
        )
        lines.append("")
        lines.append(ch["content"])
        lines.append("")

    md_bytes = "\n".join(lines).encode("utf-8")
    filename = urllib.parse.quote(f"{stem}_{parser_name}_v{ver}.md")
    return StreamingResponse(
        io.BytesIO(md_bytes),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )