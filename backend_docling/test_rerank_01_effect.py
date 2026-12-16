import gc
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sentence_transformers import CrossEncoder, SentenceTransformer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

OUT_DIR = Path("./outputs_afternoon_rerank")
OUT_DIR.mkdir(parents=True, exist_ok=True)

CSV_CANDIDATES = [
    Path("./outputs_chunking_2track/chunking_only_2track_all_chunks.csv"),
    Path("./chunking_only_2track_all_chunks.csv"),
    Path(r"C:\Users\KIM GA RYANG\Desktop\ai-rag-poc\backend_docling\outputs_chunking_2track\chunking_only_2track_all_chunks.csv"),
    Path(r"C:\rag_backend_docling\outputs_chunking_2track\chunking_only_2track_all_chunks.csv"),
]
csv_path = next((p for p in CSV_CANDIDATES if p.exists()), None)
if not csv_path:
    raise FileNotFoundError("chunking_only_2track_all_chunks.csv 파일을 찾을 수 없습니다.")

QUESTIONS = [
    ("Q01", "규정/포트보안", "노트북 2번과 3번에서 허용되는 인바운드 포트 번호와 보안 통제 수칙은 무엇인가요?", "01_사내_보안_및_인프라_운영규정", ["8000", "11434", "5432"]),
    ("Q02", "규정/단서예외", "관리자 계정(admin1) 로그인 잠금 해제 조건과 동일 문서 중복 분석 요청 시 차단 상태 코드는 무엇인가요?", "01_사내_보안_및_인프라_운영규정", ["정보보안팀장", "409"]),
    ("Q03", "병합표/여과집진", "여과집진시설(백필터)에 부착해야 하는 측정기기와 설치 기준은 무엇인가요?", "02_대기오염_방지시설_측정기기_부착기준_편람", ["여과집진", "차압"]),
    ("Q04", "병합표/4종특례", "4종 및 5종 사업장의 측정기기 부착 면제 또는 특례 기준은 어떻게 되나요?", "02_대기오염_방지시설_측정기기_부착기준_편람", ["4종", "면제"]),
    ("Q05", "2단본문/VRAM방어", "8GB VRAM 환경에서 OOM 메모리 초과를 방지하기 위한 모델 운영 및 락 제어 방식은 무엇인가요?", "03_2026년_AI_RAG_기술검토_및_성능비교_보고서", ["8GB", "VRAM"]),
    ("Q06", "2단표/Docling성능", "Docling 파서의 표 추출 구조 보존 성능과 처리 시간 비교 결과는 어떻게 되나요?", "03_2026년_AI_RAG_기술검토_및_성능비교_보고서", ["Docling", "표"]),
    ("Q07", "스캔OCR/차압실측", "현장 설비 점검일지에서 여과집진기 차압 실측값과 기준 초과 여부는 어떻게 기록되어 있나요?", "04_현장설비_점검일지_및_스캔문서_OCR테스트", ["118"]),
    ("Q08", "스캔OCR/점검소견", "현장 설비 점검일지의 종합 점검 소견 및 조치 권고 사항은 무엇인가요?", "04_현장설비_점검일지_및_스캔문서_OCR테스트", ["점검", "조치"]),
    ("Q09", "연속표/오류코드", "장애대응 매뉴얼의 오류 코드표에서 WinError 10054 또는 CUDA OOM 발생 시 조치 방법은 무엇인가요?", "05_사내_장애대응_매뉴얼_및_연속표_FAQ", ["10054", "OOM"]),
    ("Q10", "FAQ/다중문서교차", "시스템 전체 장애 대응 FAQ에서 DB 연결 실패 및 OCR 경고 발생 시 권장 대응 절차는 무엇인가요?", "05_사내_장애대응_매뉴얼_및_연속표_FAQ", ["DB", "OCR"]),
]


def get_vram_mb() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).decode().strip()
        return max([int(x) for x in out.splitlines() if x.strip().isdigit()] or [0])
    except Exception:
        return 0


def main():
    df_all = pd.read_csv(csv_path)
    if "파싱_트랙" in df_all.columns:
        df_all = df_all[df_all["파싱_트랙"] == "Track1_Docling"].copy()
    df_sub = df_all[df_all["청킹_도구_전략"] == "6_Docling_HybridChunker"].copy().reset_index(drop=True)

    # 오전 확정 규칙: 120자 미만 짧은 표지 합치기 (46개 -> 36개)
    merged = []
    for doc, grp in df_sub.groupby("문서명", sort=False):
        buf = []
        for _, r in grp.sort_values("청크번호").iterrows():
            t = str(r["청크_본문"]).strip()
            if len(t) < 120:
                buf.append(t)
            else:
                merged.append({"doc": doc, "text": "\n".join(buf + [t]) if buf else t})
                buf = []
        if buf and merged:
            merged[-1]["text"] += "\n" + "\n".join(buf)
    df_chunks = pd.DataFrame(merged)

    device = "cuda" if torch.cuda.is_available() else "cpu"

    print("▶ [1단계] 오전 1위 검색 AI(KURE-v1)로 1차 후보 10개 추출 중...")
    emb_model = SentenceTransformer("nlpai-lab/KURE-v1", device=device)
    if device == "cuda":
        emb_model.half()

    inputs = ("[문서: " + df_chunks["doc"] + "]\n" + df_chunks["text"]).tolist()
    d_vecs = np.asarray(
        emb_model.encode(inputs, batch_size=8, normalize_embeddings=True, show_progress_bar=False),
        dtype=np.float32,
    )
    q_vecs = np.asarray(
        emb_model.encode([q[2] for q in QUESTIONS], normalize_embeddings=True, show_progress_bar=False),
        dtype=np.float32,
    )
    sims = np.matmul(q_vecs, d_vecs.T)

    del emb_model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    print("▶ [2단계] 재채점 AI(BAAI/bge-reranker-v2-m3) 로딩 및 정밀 재채점 중...")
    try:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device, max_length=1024)
    except TypeError:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device)
    if device == "cuda":
        reranker.model.half()

    docs, txts = df_chunks["doc"].tolist(), df_chunks["text"].tolist()

    def check_k(indices, tdoc, kws):
        joined = "\n".join([txts[i] for i in indices if docs[i] == tdoc]).lower()
        return "O" if (bool(joined) and all(k.lower() in joined for k in kws)) else "X"

    rows = []
    t_rerank_total = 0.0
    for i, (qid, qtype, qtxt, tdoc, kws) in enumerate(QUESTIONS):
        emb_rank = [int(x) for x in np.argsort(-sims[i])[:10]]

        t0 = time.perf_counter()
        pairs = [(qtxt, f"[문서: {docs[idx]}]\n{txts[idx]}") for idx in emb_rank]
        r_scores = reranker.predict(pairs, show_progress_bar=False)
        t_rerank_total += (time.perf_counter() - t0) * 1000.0

        rerank_order = [emb_rank[int(j)] for j in np.argsort(-r_scores)]
        top1_after = rerank_order[0]

        rows.append(
            {
                "qid": qid,
                "유형": qtype,
                "기존1등": check_k(emb_rank[:1], tdoc, kws),
                "리랭크1등": check_k(rerank_order[:1], tdoc, kws),
                "기존3등내": check_k(emb_rank[:3], tdoc, kws),
                "리랭크3등내": check_k(rerank_order[:3], tdoc, kws),
                "리랭크5등내": check_k(rerank_order[:5], tdoc, kws),
                "리랭크점수": round(float(np.max(r_scores)), 4),
                "리랭크_1등_미리보기": txts[top1_after][:28].replace("\n", " "),
            }
        )

    peak_vram = get_vram_mb()
    del reranker
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    df_res = pd.DataFrame(rows)
    df_res.to_csv(OUT_DIR / "rerank_01_effect.csv", index=False, encoding="utf-8-sig")

    print(f"\n=== [오후 실습 1 결과] 재채점 AI(리랭커) 전 vs 후 (질의당 시간: {t_rerank_total/10:.1f}ms / VRAM: {peak_vram}MB) ===")
    print(df_res.to_string(index=False))

    print("\n▶ [핵심 요약] 리랭커 & 뽑는 개수(top_n) 변화에 따른 전체 정답률:")
    print(f"  1) 기존 임베딩 1등만 볼 때 : {(df_res['기존1등']=='O').mean()*100:.0f}% ({(df_res['기존1등']=='O').sum()}/10)")
    print(f"  2) 리랭커 적용 후 1등 볼 때: {(df_res['리랭크1등']=='O').mean()*100:.0f}% ({(df_res['리랭크1등']=='O').sum()}/10)")
    print(f"  3) 리랭커 적용 후 3등 내   : {(df_res['리랭크3등내']=='O').mean()*100:.0f}% ({(df_res['리랭크3등내']=='O').sum()}/10)")
    print(f"  4) 리랭커 적용 후 5등 내   : {(df_res['리랭크5등내']=='O').mean()*100:.0f}% ({(df_res['리랭크5등내']=='O').sum()}/10)")


if __name__ == "__main__":
    main()