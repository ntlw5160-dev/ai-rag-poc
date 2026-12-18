
import csv
import gc
import hashlib
import io
import json
import os
import re
import secrets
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
from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pgvector.psycopg2 import register_vector
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel, Field

load_dotenv()

# ============================================================
# 환경변수 로드 (.env 기준)
# 구버전 .env(EMBEDDING_MODEL=bge-m3:latest, LLM_MODEL=qwen3.5:4b)의
# 간섭을 피하기 위해 최적 조합은 RAG_* 키로 분리합니다.
# ============================================================
DB_HOST = os.getenv("DB_HOST", "10.11.11.13")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "ragpass1234")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
PARSER_TYPE = os.getenv("PARSER_TYPE", "DOCLING")

EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", "nlpai-lab/KURE-v1")
RERANKER_MODEL = os.getenv("RAG_RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
LLM_MODEL = os.getenv("RAG_LLM_MODEL", "qwen3:8b")

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB 제한
TABLE_MAX_CHARS = 3000
MIN_CHUNK_CHARS = 120             # 120자 미만 짧은 표지 조각 병합 기준
DEFAULT_FETCH_K = 10              # 1차 pgvector 검색 후보 수
DEFAULT_TOP_N = 3                 # 2차 리랭킹 후 최종 근거 수
STAGE1_VEC_THRESHOLD = 0.55       # 1차 임베딩 입구 차단 임계값
STAGE2_RERANK_THRESHOLD = 0.30    # 2차 리랭커 정밀 차단 임계값
LLM_NUM_CTX = 4096
LLM_TEMPERATURE = 0.0
SECTION_LABELS = {"section_header", "title"}

# 8GB VRAM 보호용 전역 GPU Lock 및 세션 저장소
GPU_LOCK = threading.Lock()
_CONVERTER_LOCK = threading.Lock()
_DOCLING_CONVERTER: Optional[DocumentConverter] = None
ACTIVE_SESSIONS: dict[str, dict] = {}

app = FastAPI(
    title="AI 문서전처리 및 RAG 질의응답 API (1차: Docling 최적 조합)",
    version="2.0.0",
    description=(
        "노트북 2(GPU) FastAPI 백엔드 — 인증, 문서 등록, Docling 전처리 분석, "
        "KURE-v1(0.55) + bge-reranker-v2-m3(0.30) + qwen3:8b RAG API"
    ),
)


# ============================================================
# 요청 스키마 (Pydantic Models)
# ============================================================
class LoginRequest(BaseModel):
    login_id: str = Field(..., example="admin1", description="사전 발급 로그인 ID")
    password: str = Field(..., example="admin1234!", description="비밀번호")


class RagAskRequest(BaseModel):
    question: str = Field(
        ...,
        example="여과집진시설에 부착해야 하는 측정기기와 설치 기준은 무엇인가요?",
        description="질문 원문",
    )
    result_id: Optional[int] = Field(
        None,
        example=None,
        description="특정 결과 버전 ID (비워두면 KURE-v1 최신 완료 버전 전체 자동 검색)",
    )
    top_k: int = Field(
        DEFAULT_TOP_N,
        ge=1,
        le=10,
        description="리랭킹 후 답변 생성에 전달할 최종 근거 청크 수 (기본 3)",
    )
    fetch_k: int = Field(
        DEFAULT_FETCH_K,
        ge=3,
        le=30,
        description="1차 pgvector 검색 후보 청크 수 (기본 10)",
    )
    asked_by: int = Field(1, description="질의 사용자 user_id (기본값 1: admin1)")
    llm_model: Optional[str] = Field(
        None,
        example="qwen3:8b",
        description="사용할 Ollama LLM (미지정 시 qwen3:8b)",
    )


# ============================================================
# DB · GPU 메모리 · Docling · 인증 유틸리티
# ============================================================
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


def clear_torch_vram(obj=None):
    """PyTorch GPU 메모리(VRAM)를 즉시 해제합니다."""
    if obj is not None:
        del obj
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def release_docling_converter():
    """분석 작업 종료 후 Docling 모델이 쥐고 있는 VRAM을 반납해 qwen3:8b 공간을 확보합니다."""
    global _DOCLING_CONVERTER
    with _CONVERTER_LOCK:
        old = _DOCLING_CONVERTER
        _DOCLING_CONVERTER = None
    clear_torch_vram(old)


def verify_password(plain_password: str, stored_hash: str) -> bool:
    """bcrypt 해시 및 초기 테스트 평문/SHA-256을 모두 안전하게 검증합니다."""
    if not stored_hash:
        return False
    if stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            import bcrypt
            return bcrypt.checkpw(plain_password.encode("utf-8"), stored_hash.encode("utf-8"))
        except Exception:
            try:
                from passlib.context import CryptContext
                pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
                return pwd_ctx.verify(plain_password, stored_hash)
            except Exception:
                return False
    if plain_password == stored_hash:
        return True
    return hashlib.sha256(plain_password.encode("utf-8")).hexdigest() == stored_hash


def get_docling_converter() -> DocumentConverter:
    """Docling GPU + 한국어 EasyOCR 엔진을 초기화합니다."""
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
# 파싱 후처리 · OCR 경고 감지 · 청킹 · 병합/이름표 · 모델 유틸리티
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


def merge_short_and_label_chunks(
    chunks: list[dict],
    file_name: str,
    min_chars: int = MIN_CHUNK_CHARS,
) -> list[dict]:
    """120자 미만 짧은 표지 조각을 다음 본문 앞에 병합하고 [문서: 파일명] 이름표를 부착합니다."""
    doc_stem = Path(file_name).stem
    label_prefix = f"[문서: {doc_stem}]\n"

    merged: list[dict] = []
    pending_texts: list[str] = []
    pending_page = 1
    pending_sec = "개요"
    pending_type = "TEXT"
    pending_warn = False

    for ch in chunks:
        txt = (ch.get("content") or "").strip()
        if not txt:
            continue
        if len(txt) < min_chars:
            if not pending_texts:
                pending_page = ch["page_no"]
                pending_sec = ch["section_title"]
                pending_type = ch["element_type"]
                pending_warn = bool(ch["is_ocr_warning"])
            else:
                pending_warn = pending_warn or bool(ch["is_ocr_warning"])
            pending_texts.append(txt)
        else:
            if pending_texts:
                combined = "\n".join(pending_texts + [txt])
                merged.append(
                    {
                        "content": combined,
                        "page_no": pending_page,
                        "section_title": ch["section_title"] or pending_sec,
                        "element_type": ch["element_type"],
                        "is_ocr_warning": pending_warn or bool(ch["is_ocr_warning"]),
                    }
                )
                pending_texts = []
                pending_warn = False
            else:
                merged.append(dict(ch, content=txt))

    if pending_texts:
        tail = "\n".join(pending_texts)
        if merged:
            merged[-1]["content"] = merged[-1]["content"] + "\n" + tail
            merged[-1]["is_ocr_warning"] = bool(merged[-1]["is_ocr_warning"]) or pending_warn
        else:
            merged.append(
                {
                    "content": tail,
                    "page_no": pending_page,
                    "section_title": pending_sec,
                    "element_type": pending_type,
                    "is_ocr_warning": pending_warn,
                }
            )

    for item in merged:
        if not item["content"].startswith("[문서: "):
            item["content"] = label_prefix + item["content"]
    return merged


def chunk_blocks(
    blocks: list[dict],
    warning_page_nos: set[int],
    chunk_strategy: str = "BY_TITLE",
    chunk_size: int = 1000,
    chunk_overlap: int = 150,
    file_name: Optional[str] = None,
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

    if file_name:
        chunks = merge_short_and_label_chunks(chunks, file_name=file_name, min_chars=MIN_CHUNK_CHARS)
    return chunks


def encode_texts_kure(texts: list[str]) -> list[np.ndarray]:
    """nlpai-lab/KURE-v1 (FP16)로 1024차원 정규화 벡터를 생성하고 즉시 VRAM을 반납합니다."""
    import torch
    from sentence_transformers import SentenceTransformer

    model = None
    try:
        device = "cpu"  # 기존: "cuda" if torch.cuda.is_available() else "cpu"
        model = SentenceTransformer(EMBEDDING_MODEL, device=device)
        if device == "cuda":
            try:
                model.half()
            except Exception:
                pass
        vecs = model.encode(
            texts,
            batch_size=8,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vecs = np.asarray(vecs, dtype=np.float32)
        if vecs.ndim != 2 or vecs.shape[1] != 1024:
            raise ValueError(f"비정상 KURE-v1 임베딩 차원 반환: {vecs.shape}")
        return [vecs[i] for i in range(vecs.shape[0])]
    finally:
        clear_torch_vram(model)


def rerank_candidates_bge(question: str, candidates: list[dict]) -> list[dict]:
    """BAAI/bge-reranker-v2-m3 (FP16)로 후보 청크를 재채점하고 즉시 VRAM을 반납합니다."""
    if not candidates:
        return []

    import torch
    from sentence_transformers import CrossEncoder

    reranker = None
    try:
        device = "cpu"  # 기존: "cuda" if torch.cuda.is_available() else "cpu"
        reranker = CrossEncoder(RERANKER_MODEL, device=device)
        if device == "cuda":
            try:
                reranker.model.half()
            except Exception:
                pass
        pairs = [[question, c["content"]] for c in candidates]
        raw_scores = reranker.predict(pairs, batch_size=8, show_progress_bar=False)
        scores = [float(s) for s in raw_scores]
        if any(s < 0.0 or s > 1.0 for s in scores):
            scores = [float(1.0 / (1.0 + np.exp(-max(min(s, 30.0), -30.0)))) for s in scores]
    finally:
        clear_torch_vram(reranker)

    ranked = []
    for c, sc in zip(candidates, scores):
        item = dict(c)
        item["rerank_score"] = round(sc, 4)
        ranked.append(item)
    ranked.sort(key=lambda x: x["rerank_score"], reverse=True)
    return ranked


def generate_llm_answer(question: str, sources: list[dict], model_name: str, retries: int = 3) -> str:
    """로컬 Ollama LLM(qwen3:8b, num_ctx=4096, temp=0.0, think=False)으로 한국어 답변을 생성합니다."""
    context_blocks = []
    for idx, src in enumerate(sources, 1):
        context_blocks.append(
            f"[근거 {idx}] 문서명: {src['file_name']} | 페이지: p.{src['page_no']} | "
            f"1차 유사도: {src['vec_score']} | 2차 리랭커: {src.get('rerank_score')}\n"
            f"{src['content']}"
        )
    context_text = "\n\n---\n\n".join(context_blocks)

    system_prompt = (
        "당신은 사내 문서를 기반으로 정확하게 답변하는 AI 어시스턴트입니다. "
        "반드시 아래 제공된 [참고 근거]에 적힌 사실과 숫자만을 바탕으로 한국어로 명확하게 답변하세요. "
        "근거에 없는 내용은 절대 추측하거나 지어내지 말고 "
        "'제공된 문서에 해당 정보가 없습니다.'라고 답하세요. "
        "답변 내용에는 출처 문서명과 페이지 번호(예: [문서명, p.1])를 함께 표기하세요."
    )
    user_prompt = f"[참고 근거]\n{context_text}\n\n[질문]\n{question}\n\n[답변]"

    payload = json.dumps(
        {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "think": False,
            "keep_alive": 0,  # 응답 완료 즉시 Ollama VRAM 반납
            "options": {
                "temperature": LLM_TEMPERATURE,
                "num_ctx": LLM_NUM_CTX,
            },
        }
    ).encode("utf-8")

    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                f"{OLLAMA_BASE_URL}/api/chat",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            raw_answer = (data.get("message", {}).get("content") or "").strip()
            cleaned = re.sub(r"<think>.*?</think>", "", raw_answer, flags=re.DOTALL).strip()
            return cleaned or raw_answer or "(모델이 빈 응답을 반환했습니다.)"
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            last_err = RuntimeError(f"Ollama HTTP {e.code}: {body}")
        except Exception as e:
            # Windows Ollama 간헐적 WinError 10054 연결 끊김 자동 재시도
            last_err = e
        if attempt < retries:
            print(f"[Ollama 재시도 {attempt}/{retries}] {type(last_err).__name__}: {last_err}")
            time.sleep(2.0)
    raise last_err


def release_ollama_vram(model_name: Optional[str] = None):
    """8GB VRAM 보호를 위해 작업 종료 시 Ollama 모델 VRAM을 반납합니다."""
    target = model_name or LLM_MODEL
    if not target:
        return
    try:
        payload = json.dumps({"model": target, "prompt": "", "keep_alive": 0}).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:
        pass


def run_analysis_pipeline(
    job_id: int,
    document_id: int,
    file_name: str,
    pdf_path: str,
    is_temp_file: bool,
    chunk_strategy: str,
    chunk_size: int,
    chunk_overlap: int,
):
    conn = None
    try:
        with GPU_LOCK:
            conn = get_db_conn(with_vector=True)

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
                file_name=file_name,
            )

            # Docling VRAM 반납 후 KURE-v1 임베딩 실행
            release_docling_converter()

            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE analysis_jobs SET current_step='EMBEDDING', progress_pct=70 WHERE job_id=%s;",
                    (job_id,),
                )
            conn.commit()

            embeddings = encode_texts_kure([ch["content"] for ch in chunks])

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
        release_docling_converter()
        clear_torch_vram()
        if is_temp_file and pdf_path and os.path.exists(pdf_path):
            try:
                os.remove(pdf_path)
            except Exception:
                pass


# ============================================================
# 1. 시스템 헬스체크 & 사용자 인증 API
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
        "embedding_model": EMBEDDING_MODEL,
        "reranker_model": RERANKER_MODEL,
        "llm_model": LLM_MODEL,
        "thresholds": {
            "stage1_vec": STAGE1_VEC_THRESHOLD,
            "stage2_rerank": STAGE2_RERANK_THRESHOLD,
        },
        "services": {
            "fastapi": "ok",
            "ollama": ollama_status,
            "postgres": db_status,
        },
    }


@app.post("/api/v1/auth/login", tags=["사용자 인증"])
def login(req: LoginRequest):
    login_id = req.login_id.strip()
    if not login_id or not req.password:
        raise HTTPException(status_code=400, detail="아이디와 비밀번호를 모두 입력해 주세요.")

    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT user_id, login_id, password_hash, user_name, role
                FROM users
                WHERE login_id = %s;
                """,
                (login_id,),
            )
            user = cur.fetchone()

    if not user or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="아이디 또는 비밀번호가 일치하지 않습니다.",
        )

    token = secrets.token_urlsafe(32)
    user_info = {
        "user_id": user["user_id"],
        "login_id": user["login_id"],
        "user_name": user["user_name"],
        "role": user["role"],
    }
    ACTIVE_SESSIONS[token] = user_info
    return {
        "message": f"{user['user_name']}님 환영합니다.",
        "access_token": token,
        "token_type": "bearer",
        "user": user_info,
    }


@app.post("/api/v1/auth/logout", tags=["사용자 인증"])
def logout(authorization: Optional[str] = Header(None)):
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        ACTIVE_SESSIONS.pop(token, None)
    return {"message": "로그아웃되었습니다."}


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
                SELECT d.document_id, d.file_name, d.file_path, d.page_count, d.file_size_bytes,
                       d.file_hash, d.doc_status, u.user_name AS uploader_name, d.uploaded_at,
                       lr.result_id AS latest_result_id,
                       lr.result_version AS latest_result_version,
                       lr.chunk_count AS latest_chunk_count,
                       lr.embedding_model AS latest_embedding_model
                FROM documents d
                JOIN users u ON d.uploaded_by = u.user_id
                LEFT JOIN LATERAL (
                    SELECT result_id, result_version, chunk_count, embedding_model
                    FROM analysis_results
                    WHERE document_id = d.document_id AND parser_type = %s
                    ORDER BY (embedding_model = %s) DESC, result_version DESC
                    LIMIT 1
                ) lr ON TRUE
                ORDER BY d.uploaded_at DESC;
                """,
                (PARSER_TYPE, EMBEDDING_MODEL),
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
            doc_row["file_name"],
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


# ============================================================
# 5. RAG 질의응답 API (KURE-v1 0.55 → bge-reranker 0.30 → qwen3:8b)
# ============================================================
@app.post("/api/v1/rag/ask", tags=["RAG 질의응답"])
def ask_rag(req: RagAskRequest):
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="질문을 입력해 주세요.")

    active_llm = (req.llm_model or LLM_MODEL).strip()
    actual_fetch_k = max(req.fetch_k, req.top_k, DEFAULT_FETCH_K)
    t0 = time.perf_counter()

    with GPU_LOCK:
        try:
            # 1) 질문 임베딩 생성 (KURE-v1 FP16 · 완료 즉시 VRAM 반납)
            q_emb = encode_texts_kure([question])[0]

            # 2) 검색 대상 버전 결정 (KURE-v1 벡터 공간 일관성 보장)
            with get_db_conn(with_vector=True) as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    if req.result_id is not None:
                        cur.execute(
                            """
                            SELECT result_id, document_id, embedding_model
                            FROM analysis_results
                            WHERE result_id = %s;
                            """,
                            (req.result_id,),
                        )
                        target_row = cur.fetchone()
                        if not target_row:
                            raise HTTPException(status_code=404, detail=f"result_id={req.result_id} 결과를 찾을 수 없습니다.")
                        if target_row["embedding_model"] != EMBEDDING_MODEL:
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    f"선택한 result_id={req.result_id}는 '{target_row['embedding_model']}'로 적재되어 "
                                    f"현재 검색 모델('{EMBEDDING_MODEL}')과 좌표계가 다릅니다."
                                ),
                            )
                        target_result_ids = [req.result_id]
                        searched_doc_count = 1
                    else:
                        cur.execute(
                            """
                            SELECT DISTINCT ON (r.document_id) r.result_id, r.document_id
                            FROM analysis_results r
                            WHERE r.parser_type = %s AND r.embedding_model = %s
                            ORDER BY r.document_id, r.result_version DESC;
                            """,
                            (PARSER_TYPE, EMBEDDING_MODEL),
                        )
                        latest_rows = cur.fetchall()
                        if not latest_rows:
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    f"'{EMBEDDING_MODEL}' 기준으로 적재된 분석 결과가 없습니다. "
                                    "먼저 문서를 적재하거나 분석해 주세요."
                                ),
                            )
                        target_result_ids = [r["result_id"] for r in latest_rows]
                        searched_doc_count = len(latest_rows)

                    # 3) pgvector 코사인 유사도 1차 후보 검색 (fetch_k=10)
                    cur.execute(
                        """
                        SELECT c.chunk_id, c.result_id, r.document_id, d.file_name,
                               r.result_version, c.chunk_index, c.page_no,
                               c.section_title, c.element_type, c.is_ocr_warning,
                               c.content,
                               ROUND((1 - (c.embedding <=> %s))::numeric, 4) AS similarity_score
                        FROM document_chunks c
                        JOIN analysis_results r ON c.result_id = r.result_id
                        JOIN documents d ON r.document_id = d.document_id
                        WHERE c.result_id = ANY(%s)
                        ORDER BY c.embedding <=> %s ASC
                        LIMIT %s;
                        """,
                        (q_emb, target_result_ids, q_emb, actual_fetch_k),
                    )
                    rows = cur.fetchall()

            candidates = []
            for r in rows:
                item = dict(r)
                score_val = float(item["similarity_score"])
                item["similarity_score"] = score_val
                item["vec_score"] = score_val
                item["rerank_score"] = None
                candidates.append(item)

            max_vec_sim = candidates[0]["vec_score"] if candidates else 0.0
            max_rerank_score = None
            blocked_stage = None

            # 4) 1차 입구 차단 (0.55 미만) -> 2차 리랭커 (0.30 미만) -> LLM 답변 생성
            if not candidates or max_vec_sim < STAGE1_VEC_THRESHOLD:
                is_grounded = False
                blocked_stage = "STAGE1_VECTOR"
                sources = candidates[: req.top_k]
                answer = (
                    "업로드된 참고 문서에서 해당 질문과 충분히 일치하는 근거를 찾지 못했습니다 "
                    f"(1차 벡터 유사도: {max_vec_sim:.4f} / 기준치: {STAGE1_VEC_THRESHOLD}). "
                    "질문을 구체화하거나 관련 문서를 추가로 등록해 주세요."
                )
            else:
                ranked = rerank_candidates_bge(question, candidates)
                max_rerank_score = ranked[0]["rerank_score"] if ranked else 0.0
                sources = ranked[: req.top_k]

                if not ranked or max_rerank_score < STAGE2_RERANK_THRESHOLD:
                    is_grounded = False
                    blocked_stage = "STAGE2_RERANK"
                    answer = (
                        "키워드가 일부 겹치는 문서는 있으나 질문에 정확히 부합하는 근거가 부족합니다 "
                        f"(1차 유사도: {max_vec_sim:.4f} / 2차 리랭커: {max_rerank_score:.4f} / "
                        f"기준치: {STAGE2_RERANK_THRESHOLD}). 질문을 더 구체화해 주세요."
                    )
                else:
                    is_grounded = True
                    answer = generate_llm_answer(question, sources, active_llm)

            latency_ms = int((time.perf_counter() - t0) * 1000)

            # 5) 질의 이력 DB 저장 (v3.1 / v3.2 스키마 자동 호환)
            retrieved_meta = [
                {
                    "chunk_id": s["chunk_id"],
                    "result_id": s["result_id"],
                    "file_name": s["file_name"],
                    "page_no": s["page_no"],
                    "section_title": s["section_title"],
                    "similarity_score": s["similarity_score"],
                    "vec_score": s["vec_score"],
                    "rerank_score": s["rerank_score"],
                }
                for s in sources
            ]
            log_result_id = (
                req.result_id
                if req.result_id is not None
                else (target_result_ids[0] if target_result_ids else None)
            )

            with get_db_conn() as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_name = 'rag_query_logs';
                        """
                    )
                    cols = {r["column_name"] for r in cur.fetchall()}

                    if "parser_type" in cols and "target_result_ids" in cols:
                        cur.execute(
                            """
                            INSERT INTO rag_query_logs (
                                result_id, parser_type, target_result_ids, asked_by,
                                question, top_k, llm_model, answer, is_grounded,
                                retrieved_chunks, latency_ms
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING query_log_id, created_at;
                            """,
                            (
                                req.result_id,
                                PARSER_TYPE,
                                Json(target_result_ids),
                                req.asked_by,
                                question,
                                req.top_k,
                                active_llm,
                                answer,
                                is_grounded,
                                Json(retrieved_meta),
                                latency_ms,
                            ),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO rag_query_logs (
                                result_id, asked_by, question, top_k, llm_model,
                                answer, is_grounded, retrieved_chunks, latency_ms
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING query_log_id, created_at;
                            """,
                            (
                                log_result_id,
                                req.asked_by,
                                question,
                                req.top_k,
                                active_llm,
                                answer,
                                is_grounded,
                                Json(retrieved_meta),
                                latency_ms,
                            ),
                        )
                    saved_log = dict(cur.fetchone())
                conn.commit()

            return {
                "query_log_id": saved_log["query_log_id"],
                "question": question,
                "answer": answer,
                "is_grounded": is_grounded,
                "blocked_stage": blocked_stage,
                "max_similarity": max_vec_sim,
                "max_rerank_score": max_rerank_score,
                "thresholds": {
                    "stage1_vec": STAGE1_VEC_THRESHOLD,
                    "stage2_rerank": STAGE2_RERANK_THRESHOLD,
                },
                "searched_doc_count": searched_doc_count,
                "target_result_ids": target_result_ids,
                "embedding_model": EMBEDDING_MODEL,
                "reranker_model": RERANKER_MODEL,
                "llm_model": active_llm,
                "latency_ms": latency_ms,
                "sources": sources,
                "created_at": saved_log["created_at"],
            }
        except HTTPException:
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"노트북 2번 Ollama 서버 연결에 실패했습니다: {e}",
            )
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"RAG 질의응답 처리 중 오류 발생: {e}",
            )
        finally:
            release_ollama_vram(active_llm)
            clear_torch_vram()


@app.get("/api/v1/rag/queries", tags=["RAG 질의응답"])
def list_rag_queries(
    result_id: Optional[int] = Query(None, description="특정 결과 버전 ID 필터 (선택)"),
    limit: int = Query(30, ge=1, le=200, description="조회 건수"),
):
    with get_db_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if result_id is not None:
                cur.execute(
                    """
                    SELECT q.query_log_id, q.result_id, q.asked_by, u.user_name AS asker_name,
                           q.question, q.top_k, q.llm_model, q.answer, q.is_grounded,
                           q.retrieved_chunks, q.latency_ms, q.created_at
                    FROM rag_query_logs q
                    LEFT JOIN users u ON q.asked_by = u.user_id
                    WHERE q.result_id = %s
                    ORDER BY q.created_at DESC
                    LIMIT %s;
                    """,
                    (result_id, limit),
                )
            else:
                cur.execute(
                    """
                    SELECT q.query_log_id, q.result_id, q.asked_by, u.user_name AS asker_name,
                           q.question, q.top_k, q.llm_model, q.answer, q.is_grounded,
                           q.retrieved_chunks, q.latency_ms, q.created_at
                    FROM rag_query_logs q
                    LEFT JOIN users u ON q.asked_by = u.user_id
                    ORDER BY q.created_at DESC
                    LIMIT %s;
                    """,
                    (limit,),
                )
            rows = [dict(r) for r in cur.fetchall()]
            return {"total": len(rows), "queries": rows}