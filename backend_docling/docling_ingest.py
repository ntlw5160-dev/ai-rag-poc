import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import psycopg2
from docling_core.types.doc import DoclingDocument
from dotenv import load_dotenv
from pgvector.psycopg2 import register_vector
from psycopg2.extras import Json, RealDictCursor

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

load_dotenv()

DB_HOST = os.getenv("DB_HOST", "10.11.11.13")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "ragpass1234")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3:latest")
PARSER_TYPE = os.getenv("PARSER_TYPE", "DOCLING")

OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "C:/rag_backend_docling/outputs_batch"))

CHUNK_STRATEGY = "BY_TITLE"
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150
TABLE_MAX_CHARS = 3000
REQUESTED_BY = 1
SKIP_ANALYZED = os.getenv("SKIP_ANALYZED", "0") == "1"

SECTION_LABELS = {"section_header", "title"}


def get_db_conn():
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=5,
    )
    register_vector(conn)
    return conn


def get_embedding(text: str, retries: int = 3) -> np.ndarray:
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
                raise ValueError(f"비정상 임베딩 차원 반환: {len(emb) if emb else 0} / 응답={str(data)[:200]}")
            return np.array(emb, dtype=np.float32)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            last_err = RuntimeError(f"Ollama HTTP {e.code}: {body} (텍스트 길이 {len(text)}자)")
        except Exception as e:
            last_err = e
        if attempt < retries:
            time.sleep(2)
    raise last_err


def release_ollama_vram():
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


def clean_identifier_spacing(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"([A-Za-z0-9])\s*\\?_\s*([A-Za-z0-9])", r"\1_\2", text)
    text = re.sub(r"([A-Za-z0-9])-+\s+([A-Za-z0-9])", r"\1-\2", text)
    return text


def is_meaningful_text(text: str) -> bool:
    alnum = re.findall(r"[가-힣A-Za-z0-9]", text)
    return len(alnum) >= 2


def label_of(item) -> str:
    lbl = getattr(item, "label", "")
    return str(getattr(lbl, "value", lbl)).lower()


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


def extract_blocks(doc: DoclingDocument, picture_pages: set[int]) -> list[dict]:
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
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[dict]:
    chunks = []
    buf_texts: list[str] = []
    buf_len = 0
    buf_page = 1
    buf_sec = "개요"
    buf_type = "TEXT"
    buf_is_tail_only = False

    def emit(content, page, sec, etype):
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

        if buf_texts and blk["section_title"] != buf_sec:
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


def build_chunks_from_docling_json(
    json_path: Path,
    picture_pages: set[int],
    warning_page_nos: set[int],
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[dict]:
    raw_dict = json.loads(json_path.read_text(encoding="utf-8"))
    doc = DoclingDocument.model_validate(raw_dict)
    blocks = extract_blocks(doc, picture_pages)
    return chunk_blocks(blocks, warning_page_nos, chunk_size, chunk_overlap)


def process_document(conn, doc_row: dict, summary_map: dict) -> bool:
    doc_id = doc_row["document_id"]
    file_name = doc_row["file_name"]
    total_pages = doc_row["page_count"]
    stem = Path(file_name).stem
    json_path = OUTPUT_DIR / stem / f"{stem}_docling.json"

    if not json_path.exists():
        print(f"  [건너뜀] 파싱 JSON 없음: {json_path}")
        return False

    meta = summary_map.get(file_name, {})
    pic_pages = set(meta.get("picture_pages", []))
    warn_list = meta.get("ocr_warning_pages", [])
    warn_page_nos = {w["page_no"] for w in warn_list}

    t0 = time.perf_counter()
    print(f"  ▶ [doc_id={doc_id}] {file_name} 처리 중...")

    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            INSERT INTO analysis_jobs (
                document_id, parser_type, chunk_strategy, chunk_size, chunk_overlap,
                status, current_step, progress_pct, processed_pages, total_pages,
                requested_by, started_at
            )
            VALUES (%s, %s, %s, %s, %s, 'PROCESSING', 'CHUNKING', 40, %s, %s, %s, NOW())
            RETURNING job_id;
            """,
            (doc_id, PARSER_TYPE, CHUNK_STRATEGY, CHUNK_SIZE, CHUNK_OVERLAP,
             total_pages, total_pages, REQUESTED_BY),
        )
        job_id = cur.fetchone()["job_id"]
    conn.commit()

    try:
        chunks = build_chunks_from_docling_json(json_path, pic_pages, warn_page_nos)

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE analysis_jobs SET current_step='EMBEDDING', progress_pct=70 WHERE job_id=%s;",
                (job_id,),
            )
        conn.commit()

        embeddings = []
        for i, ch in enumerate(chunks, 1):
            embeddings.append(get_embedding(ch["content"]))
            if i % 20 == 0 or i == len(chunks):
                print(f"      임베딩 {i}/{len(chunks)}")

        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT COALESCE(MAX(result_version), 0) + 1 AS next_ver
                FROM analysis_results
                WHERE document_id = %s AND parser_type = %s;
                """,
                (doc_id, PARSER_TYPE),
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
                (doc_id, job_id, next_ver, PARSER_TYPE, EMBEDDING_MODEL,
                 len(chunks), len(pic_pages), Json(warn_list) if warn_list else None),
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
                    (result_id, idx, ch["content"], ch["page_no"], ch["section_title"],
                     ch["element_type"], None, ch["is_ocr_warning"], emb),
                )

            cur.execute(
                """
                UPDATE analysis_jobs
                SET status='COMPLETED', current_step='SAVING', progress_pct=100, finished_at=NOW()
                WHERE job_id=%s;
                """,
                (job_id,),
            )
            cur.execute("UPDATE documents SET doc_status='ANALYZED' WHERE document_id=%s;", (doc_id,))
        conn.commit()

    except Exception as e:
        conn.rollback()
        print(f"      ❌ 실패: {type(e).__name__}: {e}")
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE analysis_jobs SET status='FAILED', finished_at=NOW() WHERE job_id=%s;",
                    (job_id,),
                )
            conn.commit()
        except Exception as e2:
            conn.rollback()
            print(f"      (FAILED 상태 기록도 실패: {e2})")
        return False

    elapsed = round(time.perf_counter() - t0, 2)
    print(
        f"      ✅ 적재 완료 ({elapsed}초) | result_id={result_id} (v{next_ver}) | "
        f"청크 {len(chunks)}개 | OCR 경고 페이지={sorted(warn_page_nos)}"
    )
    return True


def main():
    summary_path = OUTPUT_DIR / "batch_summary.json"
    summary_map = {}
    if summary_path.exists():
        for item in json.loads(summary_path.read_text(encoding="utf-8")):
            summary_map[item["file_name"]] = item
    else:
        print(f"[주의] batch_summary.json 없음: {summary_path} (OCR 경고·그림 페이지 정보 없이 진행)")

    conn = None
    try:
        conn = get_db_conn()
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM documents ORDER BY document_id ASC;")
            docs = cur.fetchall()
        conn.commit()

        if not docs:
            print("[오류] DB documents 테이블에 등록된 문서가 없습니다.")
            return

        if SKIP_ANALYZED:
            docs = [d for d in docs if d.get("doc_status") != "ANALYZED"]

        print(f"[1/2] DB 등록 문서 {len(docs)}건에 대해 청킹·임베딩·pgvector 적재를 시작합니다.\n")

        ok = fail = 0
        for doc_row in docs:
            if process_document(conn, doc_row, summary_map):
                ok += 1
            else:
                fail += 1

        print(f"\n[2/2] pgvector 적재 종료 — 성공 {ok}건 / 실패·건너뜀 {fail}건")
    finally:
        if conn is not None:
            conn.close()
        release_ollama_vram()


if __name__ == "__main__":
    main()