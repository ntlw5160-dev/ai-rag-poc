import gc
import math
import re
import sys
import time
from collections import Counter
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
    ("Q08", "스캔OCR/점검소견", "현장 설비 점검일지의 종합 점검 소견 및 조치 권고 사항은 무엇인가요?", "04_현장설비_점검일지_및_스캔문서_OCR테스트", ["종합 소견"]),
    ("Q09", "연속표/오류코드", "장애대응 매뉴얼의 오류 코드표에서 WinError 10054 또는 CUDA OOM 발생 시 조치 방법은 무엇인가요?", "05_사내_장애대응_매뉴얼_및_연속표_FAQ", ["오류 코드"]),
    ("Q10", "FAQ/다중문서교차", "시스템 전체 장애 대응 FAQ에서 DB 연결 실패 및 OCR 경고 발생 시 권장 대응 절차는 무엇인가요?", "05_사내_장애대응_매뉴얼_및_연속표_FAQ", ["DB", "OCR"]),
]

TRICKY_TRAPS = [
    ("T04_유사함정", "AWS 클라우드 GPU 서버 인스턴스의 시간당 과금 단가는 얼마인가요?"),
    ("T05_유사함정", "탈질설비(SCR) 촉매 교체 주기와 암모니아 주입량 기준은 무엇인가요?"),
    ("T06_유사함정", "노트북 4번과 5번 서버의 IP 주소와 리눅스 방화벽 설정 방법은 무엇인가요?"),
]


def tokenize_ko_en(text: str) -> list[str]:
    words = re.findall(r"[가-힣a-zA-Z0-9]+", text.lower())
    tokens = list(words)
    for w in words:
        if len(w) >= 3 and re.match(r"^[가-힣]+$", w):
            for idx in range(len(w) - 1):
                tokens.append(w[idx : idx + 2])
    return tokens


class SimpleBM25:
    def __init__(self, corpus: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs_tokens = [tokenize_ko_en(doc) for doc in corpus]
        self.n_docs = len(self.docs_tokens)
        self.avgdl = sum(len(d) for d in self.docs_tokens) / max(self.n_docs, 1)
        self.doc_freqs = Counter()
        for toks in self.docs_tokens:
            for t in set(toks):
                self.doc_freqs[t] += 1

    def get_scores(self, query: str) -> np.ndarray:
        q_toks = tokenize_ko_en(query)
        scores = np.zeros(self.n_docs, dtype=np.float32)
        for i, d_toks in enumerate(self.docs_tokens):
            if not d_toks:
                continue
            tf_map = Counter(d_toks)
            dl = len(d_toks)
            s = 0.0
            for qt in q_toks:
                if qt not in tf_map:
                    continue
                df = self.doc_freqs[qt]
                idf = math.log((self.n_docs - df + 0.5) / (df + 0.5) + 1.0)
                tf = tf_map[qt]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / self.avgdl))
                s += idf * ((tf * (self.k1 + 1.0)) / denom)
            scores[i] = s
        return scores


def normalize_scores(arr: np.ndarray) -> np.ndarray:
    mn, mx = float(np.min(arr)), float(np.max(arr))
    if mx - mn < 1e-8:
        return np.zeros_like(arr)
    return (arr - mn) / (mx - mn)


def main():
    df_all = pd.read_csv(csv_path)
    if "파싱_트랙" in df_all.columns:
        df_all = df_all[df_all["파싱_트랙"] == "Track1_Docling"].copy()
    df_sub = df_all[df_all["청킹_도구_전략"] == "6_Docling_HybridChunker"].copy().reset_index(drop=True)

    # 오전 확정 규칙: 120자 미만 표지 합치기 (36개 조각)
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

    docs = df_chunks["doc"].tolist()
    txts = df_chunks["text"].tolist()
    full_inputs = [f"[문서: {d}]\n{t}" for d, t in zip(docs, txts)]

    device = "cuda" if torch.cuda.is_available() else "cpu"

    print("▶ [1단계] 뜻 검색(KURE-v1) + 단어 검색(BM25) 점수 계산 중...")
    emb_model = SentenceTransformer("nlpai-lab/KURE-v1", device=device)
    if device == "cuda":
        emb_model.half()

    d_vecs = np.asarray(
        emb_model.encode(full_inputs, batch_size=8, normalize_embeddings=True, show_progress_bar=False),
        dtype=np.float32,
    )
    q_vecs = np.asarray(
        emb_model.encode([q[2] for q in QUESTIONS], normalize_embeddings=True, show_progress_bar=False),
        dtype=np.float32,
    )
    trap_vecs = np.asarray(
        emb_model.encode([t[1] for t in TRICKY_TRAPS], normalize_embeddings=True, show_progress_bar=False),
        dtype=np.float32,
    )

    del emb_model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    bm25 = SimpleBM25(full_inputs)
    vec_sims = np.matmul(q_vecs, d_vecs.T)
    bm25_sims = np.vstack([bm25.get_scores(q[2]) for q in QUESTIONS])

    print("▶ [2단계] 재채점 AI(bge-reranker-v2-m3)로 후보 개수(fetch_k) 및 하이브리드 비율 테스트 중...")
    try:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device, max_length=1024)
    except TypeError:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device)
    if device == "cuda":
        reranker.model.half()

    def check_hit(indices, tdoc, kws):
        joined = "\n".join([txts[i] for i in indices if docs[i] == tdoc]).lower()
        return int(bool(joined) and all(k.lower() in joined for k in kws))

    # 실험 A: 1차 후보 개수(fetch_k = 5 vs 10 vs 15) 비교 (최종 3개 선택 기준)
    fetch_rows = []
    for fk in [5, 10, 15]:
        hit1_list, hit3_list = [], []
        t_sum = 0.0
        for i, (_, _, qtxt, tdoc, kws) in enumerate(QUESTIONS):
            cand_idx = [int(x) for x in np.argsort(-vec_sims[i])[:fk]]
            t0 = time.perf_counter()
            r_scores = reranker.predict([(qtxt, full_inputs[idx]) for idx in cand_idx], show_progress_bar=False)
            t_sum += (time.perf_counter() - t0) * 1000.0
            ordered = [cand_idx[int(j)] for j in np.argsort(-r_scores)]
            hit1_list.append(check_hit(ordered[:1], tdoc, kws))
            hit3_list.append(check_hit(ordered[:3], tdoc, kws))
        fetch_rows.append(
            {
                "후보개수(fetch_k)": f"{fk}개 뽑아서 재채점",
                "1등_정답률": f"{np.mean(hit1_list)*100:.0f}% ({sum(hit1_list)}/10)",
                "3등내_정답률": f"{np.mean(hit3_list)*100:.0f}% ({sum(hit3_list)}/10)",
                "질의당_재채점시간(ms)": round(t_sum / len(QUESTIONS), 1),
            }
        )

    # 실험 B: 뜻 검색 + 단어 찾기(BM25) 비율 비교 (fetch_k=10 고정)
    hybrid_rows = []
    for alpha, label in [(1.0, "10:0 (순수 뜻 검색만)"), (0.7, "7:3 (뜻 70% + 단어 30%)"), (0.5, "5:5 (뜻 50% + 단어 50%)")]:
        hit1_list, hit3_list = [], []
        q05_ok, q07_ok = "X", "X"
        for i, (qid, _, qtxt, tdoc, kws) in enumerate(QUESTIONS):
            v_norm = normalize_scores(vec_sims[i])
            b_norm = normalize_scores(bm25_sims[i])
            comb = alpha * v_norm + (1.0 - alpha) * b_norm
            cand_idx = [int(x) for x in np.argsort(-comb)[:10]]
            r_scores = reranker.predict([(qtxt, full_inputs[idx]) for idx in cand_idx], show_progress_bar=False)
            ordered = [cand_idx[int(j)] for j in np.argsort(-r_scores)]
            h1 = check_hit(ordered[:1], tdoc, kws)
            h3 = check_hit(ordered[:3], tdoc, kws)
            hit1_list.append(h1)
            hit3_list.append(h3)
            if qid == "Q05":
                q05_ok = "O" if h1 else "X"
            if qid == "Q07":
                q07_ok = "O" if h1 else "X"
        hybrid_rows.append(
            {
                "검색_비율(뜻:단어)": label,
                "1등_정답률": f"{np.mean(hit1_list)*100:.0f}% ({sum(hit1_list)}/10)",
                "3등내_정답률": f"{np.mean(hit3_list)*100:.0f}% ({sum(hit3_list)}/10)",
                "Q05(VRAM)1등": q05_ok,
                "Q07(스캔차압)1등": q07_ok,
            }
        )

    # 실험 C: 교묘한 함정 질문 3종 리랭커 점수 확인
    trap_sims = np.matmul(trap_vecs, d_vecs.T)
    trap_rows = []
    for i, (tid, t_q) in enumerate(TRICKY_TRAPS):
        cand_idx = [int(x) for x in np.argsort(-trap_sims[i])[:5]]
        r_scores = reranker.predict([(t_q, full_inputs[idx]) for idx in cand_idx], show_progress_bar=False)
        best_j = int(np.argmax(r_scores))
        trap_rows.append(
            {
                "함정ID": tid,
                "1차_임베딩점수": round(float(np.max(trap_sims[i])), 4),
                "2차_리랭커점수": round(float(r_scores[best_j]), 4),
                "가장비슷하다고뽑힌_문서": docs[cand_idx[best_j]][:22],
                "함정질문": t_q[:34],
            }
        )

    del reranker
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    df_fetch = pd.DataFrame(fetch_rows)
    df_hyb = pd.DataFrame(hybrid_rows)
    df_trap = pd.DataFrame(trap_rows)

    df_fetch.to_csv(OUT_DIR / "rerank_02_fetchk.csv", index=False, encoding="utf-8-sig")
    df_hyb.to_csv(OUT_DIR / "rerank_02_hybrid.csv", index=False, encoding="utf-8-sig")
    df_trap.to_csv(OUT_DIR / "rerank_02_traps.csv", index=False, encoding="utf-8-sig")

    print("\n=== [실험 A] 1차 후보 개수(fetch_k: 5 vs 10 vs 15) 비교 ===")
    print(df_fetch.to_string(index=False))

    print("\n=== [실험 B] 뜻 검색 + 단어 찾기(BM25) 혼합 비율 비교 ===")
    print(df_hyb.to_string(index=False))

    print("\n=== [실험 C] 교묘한 함정 질문 3종에 대한 리랭커 점수 변화 ===")
    print(df_trap.to_string(index=False))


if __name__ == "__main__":
    main()