import hashlib
import json
import os
import re
import urllib.request
import uuid
from typing import Optional

import psycopg2
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from psycopg2.extras import RealDictCursor

load_dotenv()

# 환경변수 로드 (.env 기준)
DB_HOST = os.getenv("DB_HOST", "10.11.11.13")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "ragpass1234")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://10.11.11.12:11434")
PARSER_TYPE = os.getenv("PARSER_TYPE", "DOCLING")

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB 제한

app = FastAPI(
    title="AI 문서전처리 파이프라인 API (1차: Docling)",
    version="1.0.0",
    description="노트북 2(GPU) FastAPI 백엔드 — 헬스체크 및 SHA-256 중복 방지 문서 등록 API",
)


def get_db_conn():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )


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
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        return max(len(reader.pages), 1)
    except Exception:
        matches = re.findall(rb"/Type\s*/Page\b", pdf_bytes)
        return max(len(matches), 1)


# ============================================================
# 1. 헬스체크 API (FastAPI + Ollama + PostgreSQL 상태 점검)
# ============================================================
@app.get("/health", tags=["시스템"])
def health_check():
    # 1) Ollama 연결 확인 (2초 타임아웃)
    ollama_status = "error"
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags")
        with urllib.request.urlopen(req, timeout=2) as resp:
            if resp.status == 200:
                ollama_status = "ok"
    except Exception as e:
        ollama_status = f"error: {e}"

    # 2) PostgreSQL(pgvector) 연결 확인
    db_status = "error"
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                db_status = "ok"
    except Exception as e:
        db_status = f"error: {e}"

    overall = "ok" if (ollama_status == "ok" and db_status == "ok") else "de