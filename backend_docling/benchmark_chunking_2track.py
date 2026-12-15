import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np
import pandas as pd
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ==============================================================================
# 1. 경로 및 통제 변인 설정 (임베딩 모델: bge-m3:latest 고정)
# ==============================================================================
PARSER_BENCH_DIR = Path(r"C:\rag_backend_docling\outputs_parser_bench")
BATCH_JSON_DIR = Path(r"C:\rag_backend_docling\outputs_batch")
INPUT_PDF_DIR = Path(r"C:\rag_backend_docling\test_pdfs")
OUTPUT_DIR = Path(r"C:\rag_backend_docling\outputs_chunking_2track")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
EMBEDDING_MODEL = "bge-m3:latest"


# ==============================================================================
# 2. 5종 테스트 문서 대상 표준 평가 질문 8문항
# ==============================================================================
EVAL_QUERIES = [
    {
        "qid": "Q1",
        "유형": "01_규정/포트보안",
        "target_prefix": "01_",
        "question": "사내 온프레미스 AI 시스템의 네트워크 포트 할당 및 보안 접근 통제 기준은 무엇인가요?",
        "required_keywords": ["포트", "보안", "접근"],
    },
    {
        "qid": "Q2",
        "유형": "01_규정/단서예외",
        "target_prefix": "01_",
        "question": "보안 및 인프라 운영 규정에서 예외 또는 단서 조항이 적용되는 기준은 무엇인가요?",
        "required_keywords": ["예외", "규정"],
    },
    {
        "qid": "Q3",
        "유형": "02_복합병합표(핵심)",
        "target_prefix": "02_",
        "question": "여과집진시설(백필터)의 배출시설과 방지시설에 부착해야 하는 필수 측정기기와 정상 가동 판정 기준은 무엇인가요?",
        "required_keywords": ["여과집진시설", "전류계", "차압계", "50~200"],
    },
    {
        "qid": "Q4",
        "유형": "02_병합표/기한특례",
        "target_prefix": "02_",
        "question": "4종 사업장의 기존 가동 시설에 대한 IoT 측정기기 부착 기한과 지원금 특례 기준은 무엇인가요?",
        "required_keywords": ["4종 사업장", "2024년 6월 30일", "90%"],
    },
    {
        "qid": "Q5",
        "유형": "03_2단레이아웃/본문",
        "target_prefix": "03_",
        "question": "RTX 4060 8GB VRAM 환경에서 CUDA Out-Of-Memory 오류를 방지하기 위한 두 가지 방어 기제는 무엇인가요?",
        "required_keywords": ["OLLAMA_KEEP_ALIVE=0", "GPU 락"],
    },
    {
        "qid": "Q6",
        "유형": "03_2단레이아웃/표",
        "target_prefix": "03_",
        "question": "예비 벤치마크 요약표에서 IBM Docling 2.x의 VRAM 점유량과 평균 처리 속도는 얼마인가요?",
        "required_keywords": ["Docling", "2.2 ~ 2.8 GB", "1.4초"],
    },
    {
        "qid": "Q7",
        "유형": "04_스캔문서(OCR)",
        "target_prefix": "04_",
        "question": "고양 제2사업장 대기방지시설 월간 현장 점검일지의 점검 항목과 설비 상태 기록 내용을 알려주세요.",
        "required_keywords": ["고양", "점검", "방지시설"],
    },
    {
        "qid": "Q8",
        "유형": "05_연속표/장애FAQ",
        "target_prefix": "05_",
        "question": "AI RAG 문서 분석 시스템 장애 대응 매뉴얼의 장애 유형별 원인과 복구 절차를 요약해 주세요.",
        "required_keywords": ["장애", "복구"],
    },
]


# ==============================================================================
# 3. Ollama 임베딩 호출 및 VRAM 보호 헬퍼
# ==============================================================================
def get_embedding(text: str) -> np.ndarray:
    payload = json.dumps(
        {"model": EMBEDDING_MODEL, "prompt": text, "keep_alive": "5m"}
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    vec = np.array(data["embedding"], dtype=np.float32)
    norm = np.linalg.norm(vec)
    return vec / norm if norm > 0 else vec


def release_vram() -> None:
    try:
        payload = json.dumps(
            {"model": EMBEDDING_MODEL, "prompt": "", "keep_alive": 0}
        ).encode("utf-8")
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


def clean_identifiers(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"([A-Za-z0-9])\s*\\?_\s*([A-Za-z0-9])", r"\1_\2", text)
    text = re.sub(r"([A-Za-z0-9])-+\s+([A-Za-z0-9])", r"\1-\2", text)
    return text


# ==============================================================================
# 4. 두 파싱 트랙(Docling vs PyMuPDF4LLM) 입력 데이터 로드
# ==============================================================================
def load_two_track_inputs() -> Dict[str, List[dict]]:
    """
    1단계 파싱 결과물(.md)을 Track A(Docling)와 Track B(PyMuPDF4LLM)로 각각 로드합니다.
    Docling 트랙은 HybridChunker 테스트를 위해 DoclingDocument JSON도 함께 연결합니다.
    """
    docling_mds = sorted(PARSER_BENCH_DIR.rglob("*__1_Docling_GPU_KO_OCR_.md"))
    pymupdf_mds = sorted(PARSER_BENCH_DIR.rglob("*__2_PyMuPDF4LLM.md"))

    if not docling_mds or not pymupdf_mds:
        raise FileNotFoundError(
            f"1단계 파싱 결과 파일(.md)이 부족합니다: {PARSER_BENCH_DIR}\n"
            "Docling과 PyMuPDF4LLM 결과 파일이 모두 존재하는지 확인해 주세요."
        )

    # DoclingDocument 로드 (outputs_batch JSON 우선 사용, 없을 시 PDF 1회 변환)
    dl_doc_map = {}
    try:
        from docling_core.types.doc import DoclingDocument

        for md_p in docling_mds:
            stem = md_p.parent.name
            json_p = BATCH_JSON_DIR / stem / f"{stem}_docling.json"
            if json_p.exists():
                raw = json.loads(json_p.read_text(encoding="utf-8"))
                dl_doc_map[stem] = DoclingDocument.model_validate(raw)
    except Exception as e:
        print(f"  [안내] 기존 JSON 로드 생략({e}) -> 필요 시 PDF에서 직접 로드합니다.")

    if len(dl_doc_map) < len(docling_mds):
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption

            print("  [안내] Docling_HybridChunker용 구조 객체 생성 중...")
            ocr_opt = EasyOcrOptions(lang=["ko", "en"], confidence_threshold=0.35)
            pipe_opt = PdfPipelineOptions(do_ocr=True, do_table_structure=True, ocr_options=ocr_opt)
            conv = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipe_opt)}
            )
            for md_p in docling_mds:
                stem = md_p.parent.name
                if stem not in dl_doc_map:
                    pdf_p = INPUT_PDF_DIR / f"{stem}.pdf"
                    if pdf_p.exists():
                        dl_doc_map[stem] = conv.convert(pdf_p).document
        except Exception as e:
            print(f"  [경고] Docling 구조 객체 생성 실패(HybridChunker 건너뜀): {e}")

    tracks: Dict[str, List[dict]] = {
        "Track1_Docling": [],
        "Track2_PyMuPDF4LLM": [],
    }

    for md_p in docling_mds:
        stem = md_p.parent.name
        tracks["Track1_Docling"].append(
            {
                "doc_key": stem,
                "md": md_p.read_text(encoding="utf-8"),
                "dl_doc": dl_doc_map.get(stem),
            }
        )

    for md_p in pymupdf_mds:
        stem = md_p.parent.name
        tracks["Track2_PyMuPDF4LLM"].append(
            {
                "doc_key": stem,
                "md": md_p.read_text(encoding="utf-8"),
                "dl_doc": None,
            }
        )

    return tracks


# ==============================================================================
# 5. 청킹 도구 · 전략 정의 (공통 5종 + Docling 전용 HybridChunker 1종)
# ==============================================================================
def chunk_langchain_500(doc_item: dict) -> List[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return [c.strip() for c in splitter.split_text(doc_item["md"]) if c.strip()]


def chunk_langchain_1000(doc_item: dict) -> List[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=150,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return [c.strip() for c in splitter.split_text(doc_item["md"]) if c.strip()]


def build_chonkie_strategy() -> Callable[[dict], List[str]]:
    from chonkie import SentenceChunker

    try:
        chunker = SentenceChunker(tokenizer="character", chunk_size=600, chunk_overlap=80)
    except TypeError:
        chunker = SentenceChunker(chunk_size=512, chunk_overlap=64)

    def _run(doc_item: dict) -> List[str]:
        res = chunker.chunk(doc_item["md"])
        return [
            (getattr(r, "text", str(r))).strip()
            for r in res
            if (getattr(r, "text", str(r))).strip()
        ]

    return _run


def chunk_semantic_embedding(doc_item: dict) -> List[str]:
    """인접 블록 간 bge-m3 임베딩 유사도가 급락(하위 25% 백분위)하는 경계에서 의미 분할"""
    blocks = [b.strip() for b in re.split(r"\n{2,}", doc_item["md"]) if b.strip()]
    if len(blocks) <= 1:
        return blocks

    vecs = [get_embedding(b) for b in blocks]
    sims = [float(np.dot(vecs[i], vecs[i + 1])) for i in range(len(vecs) - 1)]
    thresh = float(np.percentile(sims, 25)) if sims else 0.5

    chunks: List[str] = []
    cur = blocks[0]
    for i, sim in enumerate(sims):
        nxt = blocks[i + 1]
        if (sim < thresh and len(cur) >= 350) or (len(cur) + len(nxt) > 1200):
            chunks.append(cur.strip())
            cur = nxt
        else:
            cur += "\n\n" + nxt
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def _split_large_table_keep_header(table_md: str, max_chars: int = 1600) -> List[str]:
    if len(table_md) <= max_chars:
        return [table_md]
    lines = table_md.splitlines()
    if len(lines) < 3:
        return [table_md]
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


def chunk_markdown_header_table_keep(doc_item: dict) -> List[str]:
    """제목(#, ##, ###) 계층 분할 + 마크다운 표(|...|) 블록 무분할 보존"""
    md_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "H1"), ("##", "H2"), ("###", "H3")]
    )
    sections = md_splitter.split_text(doc_item["md"])

    final_chunks: List[str] = []
    for sec in sections:
        sec_path = " > ".join(sec.metadata.values()).strip()
        prefix = f"[{sec_path}]\n" if sec_path else ""
        body = sec.page_content.strip()
        if not body:
            continue

        blocks = [b.strip() for b in re.split(r"\n{2,}", body) if b.strip()]
        buf = prefix
        for blk in blocks:
            is_table = blk.startswith("|") and "\n|---" in blk.replace(" ", "")
            if is_table:
                if len(buf.strip()) > len(prefix.strip()):
                    final_chunks.append(buf.strip())
                    buf = prefix
                for tbl_piece in _split_large_table_keep_header(blk, max_chars=1600):
                    final_chunks.append(f"{prefix}{tbl_piece}".strip())
            else:
                if len(buf) + len(blk) > 1000 and len(buf.strip()) > len(prefix.strip()):
                    final_chunks.append(buf.strip())
                    buf = prefix
                buf += blk + "\n\n"

        if len(buf.strip()) > len(prefix.strip()):
            final_chunks.append(buf.strip())
    return final_chunks


def build_docling_hybrid_strategy() -> Callable[[dict], List[str]]:
    from docling.chunking import HybridChunker

    try:
        hybrid_chunker = HybridChunker(tokenizer="BAAI/bge-m3", merge_peers=True)
    except Exception:
        hybrid_chunker = HybridChunker(merge_peers=True)

    def _run(doc_item: dict) -> List[str]:
        dl_doc = doc_item.get("dl_doc")
        if dl_doc is None:
            return []
        out = []
        for ch in hybrid_chunker.chunk(dl_doc=dl_doc):
            txt = clean_identifiers(hybrid_chunker.contextualize(chunk=ch)).strip()
            if txt:
                out.append(txt)
        return out

    return _run


def count_broken_table_chunks(chunks: List[str]) -> int:
    broken = 0
    for c in chunks:
        pipe_lines = [
            ln.strip()
            for ln in c.splitlines()
            if ln.strip().startswith("|") and ln.strip().endswith("|")
        ]
        if not pipe_lines:
            continue
        has_sep = any(re.match(r"^\|[\s:\-\|]+\|$", ln) for ln in pipe_lines)
        if not has_sep:
            broken += 1
    return broken


# ==============================================================================
# 6. 투트랙 청킹 비교 벤치마크 실행
# ==============================================================================
def run_two_track_benchmark() -> None:
    print("[1/3] 1단계 파싱 결과물(Track 1: Docling vs Track 2: PyMuPDF4LLM) 로드 중...")
    tracks = load_two_track_inputs()
    for t_name, items in tracks.items():
        print(f"  - {t_name}: {len(items)}종 문서 로드 완료")

    common_strategies: Dict[str, Callable[[dict], List[str]]] = {
        "1_LangChain_Recursive_500": chunk_langchain_500,
        "2_LangChain_Recursive_1000": chunk_langchain_1000,
    }
    try:
        common_strategies["3_Chonkie_Sentence_600"] = build_chonkie_strategy()
        print("  - Chonkie SentenceChunker 초기화 완료")
    except Exception as e:
        print(f"  - [경고] Chonkie 로드 생략: {e}")

    common_strategies["4_Semantic_Embedding_Split"] = chunk_semantic_embedding
    common_strategies["5_MarkdownHeader_TableKeep"] = chunk_markdown_header_table_keep

    hybrid_fn = None
    try:
        hybrid_fn = build_docling_hybrid_strategy()
        print("  - Docling HybridChunker 초기화 완료 (Track 1 전용)")
    except Exception as e:
        print(f"  - [경고] Docling HybridChunker 초기화 생략: {e}")

    print("\n[2/3] 표준 평가 질문 8문항 임베딩 준비 중...")
    query_vecs = [get_embedding(q["question"]) for q in EVAL_QUERIES]

    print("[3/3] 투트랙(Docling vs PyMuPDF4LLM) × 청킹 도구 비교 실험 시작...\n")
    summary_records = []
    detail_records = []
    preview_lines = ["=== 투트랙(Docling vs PyMuPDF4LLM) × 청킹 전략별 02번·03번 분할 미리보기 ===\n"]

    try:
        for track_name, docs_list in tracks.items():
            print(f"\n==================== [{track_name}] 트랙 평가 시작 ====================")
            track_strategies = dict(common_strategies)
            if track_name == "Track1_Docling" and hybrid_fn is not None:
                if all(d.get("dl_doc") is not None for d in docs_list):
                    track_strategies["6_Docling_HybridChunker"] = hybrid_fn

            for strat_name, chunk_fn in track_strategies.items():
                t0 = time.perf_counter()
                all_chunks = []
                for d_item in docs_list:
                    for p in chunk_fn(d_item):
                        all_chunks.append((d_item["doc_key"], p))
                chunk_ms = round((time.perf_counter() - t0) * 1000, 1)

                chunk_texts = [c[1] for c in all_chunks]
                lengths = [len(t) for t in chunk_texts]
                broken_tbls = count_broken_table_chunks(chunk_texts)

                # 02번(복합병합표) 및 03번(2단문서) 청크 샘플 저장
                preview_lines.append(
                    f"\n[{track_name} | {strat_name}] 총 청크 {len(all_chunks)}개 (표절단 {broken_tbls}건)"
                )
                for prefix_chk, label_chk in [("02_", "02번_병합표"), ("03_", "03번_2단보고서")]:
                    sub_c = [c[1] for c in all_chunks if c[0].startswith(prefix_chk)]
                    preview_lines.append(f"  * {label_chk} (청크 {len(sub_c)}개):")
                    for idx_c, c_txt in enumerate(sub_c[:2], start=1):
                        preview_lines.append(f"    - 청크#{idx_c} ({len(c_txt)}자): {c_txt[:220].replace(chr(10), ' ')}")

                chunk_vecs = np.vstack([get_embedding(t) for t in chunk_texts])

                doc_hit1_cnt = doc_hit3_cnt = ev_hit1_cnt = ev_hit3_cnt = 0
                top1_scores, top3_means = [], []

                for q_info, q_vec in zip(EVAL_QUERIES, query_vecs):
                    scores = np.dot(chunk_vecs, q_vec)
                    top_idx = np.argsort(scores)[::-1][:3]

                    top1_doc, top1_text = all_chunks[top_idx[0]]
                    top1_s = round(float(scores[top_idx[0]]), 4)
                    top2_s = round(float(scores[top_idx[1]]), 4)
                    top3_m = round(float(np.mean([scores[i] for i in top_idx])), 4)

                    top3_docs = [all_chunks[i][0] for i in top_idx]
                    top3_texts = [all_chunks[i][1] for i in top_idx]

                    d_hit1 = int(top1_doc.startswith(q_info["target_prefix"]))
                    d_hit3 = int(any(d.startswith(q_info["target_prefix"]) for d in top3_docs))

                    kws = q_info["required_keywords"]
                    e_hit1 = int(d_hit1 == 1 and all(k in top1_text for k in kws))
                    e_hit3 = int(
                        any(
                            d.startswith(q_info["target_prefix"]) and all(k in t for k in kws)
                            for d, t in zip(top3_docs, top3_texts)
                        )
                    )

                    doc_hit1_cnt += d_hit1
                    doc_hit3_cnt += d_hit3
                    ev_hit1_cnt += e_hit1
                    ev_hit3_cnt += e_hit3
                    top1_scores.append(top1_s)
                    top3_means.append(top3_m)

                    detail_records.append(
                        {
                            "파싱_트랙": track_name,
                            "청킹_도구_전략": strat_name,
                            "질문ID": q_info["qid"],
                            "질문유형": q_info["유형"],
                            "질문": q_info["question"],
                            "정답_문서접두": q_info["target_prefix"],
                            "Top1_검색문서": top1_doc,
                            "문서적중_Top1": d_hit1,
                            "문서적중_Top3": d_hit3,
                            "핵심근거_완전포함_Top1": e_hit1,
                            "핵심근거_완전포함_Top3": e_hit3,
                            "Top1_유사도": top1_s,
                            "Top3_평균유사도": top3_m,
                            "1위_2위_격차": round(top1_s - top2_s, 4),
                            "Top1_근거미리보기": re.sub(r"\s+", " ", top1_text)[:120],
                        }
                    )

                n_q = len(EVAL_QUERIES)
                s_row = {
                    "파싱_트랙": track_name,
                    "청킹_도구_전략": strat_name,
                    "총_청크수": len(all_chunks),
                    "평균_청크길이(자)": round(float(np.mean(lengths)), 1),
                    "최소_길이(자)": int(np.min(lengths)),
                    "최대_길이(자)": int(np.max(lengths)),
                    "표_절단_발생수": broken_tbls,
                    "청킹시간(ms)": chunk_ms,
                    "문서적중률_Top1(%)": round(doc_hit1_cnt / n_q * 100, 1),
                    "문서적중률_Top3(%)": round(doc_hit3_cnt / n_q * 100, 1),
                    "핵심근거_완전포함률_Top1(%)": round(ev_hit1_cnt / n_q * 100, 1),
                    "핵심근거_완전포함률_Top3(%)": round(ev_hit3_cnt / n_q * 100, 1),
                    "평균_Top1_유사도": round(float(np.mean(top1_scores)), 4),
                    "평균_Top3_유사도": round(float(np.mean(top3_means)), 4),
                }
                summary_records.append(s_row)
                print(
                    f"  ▶ [{strat_name:<27}] 청크 {len(all_chunks):>2}개 | 평균 {s_row['평균_청크길이(자)']:>5.1f}자 | "
                    f"표절단 {broken_tbls:>2}건 | Top1근거포함 {s_row['핵심근거_완전포함률_Top1(%)']:>5.1f}% | "
                    f"평균Top1유사도 {s_row['평균_Top1_유사도']:.4f}"
                )
    finally:
        release_vram()

    df_sum = pd.DataFrame(summary_records)
    df_det = pd.DataFrame(detail_records)

    sum_csv = OUTPUT_DIR / "chunking_2track_summary.csv"
    det_csv = OUTPUT_DIR / "chunking_2track_detail.csv"
    prev_txt = OUTPUT_DIR / "sample_chunks_2track_preview.txt"

    df_sum.to_csv(sum_csv, index=False, encoding="utf-8-sig")
    df_det.to_csv(det_csv, index=False, encoding="utf-8-sig")
    prev_txt.write_text("\n".join(preview_lines), encoding="utf-8")

    print("\n" + "=" * 105)
    print("2단계 투트랙(Docling vs PyMuPDF4LLM) 청킹 비교 실험 완료 — 종합 요약표")
    print("=" * 105)
    print(df_sum.to_string(index=False))
    print(f"\n📊 종합 요약 CSV : {sum_csv}")
    print(f"📊 문항별 상세 CSV: {det_csv}")
    print(f"📝 청크 미리보기  : {prev_txt}")


if __name__ == "__main__":
    run_two_track_benchmark()