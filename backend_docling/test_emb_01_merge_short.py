import gc
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sentence_transformers import SentenceTransformer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

OUTPUT_DIR = Path("./outputs_embedding_extra")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CANDIDATE_CHUNK_CSVS = [
    Path("./chunking_only_2track_all_chunks.csv"),
    Path("./outputs_chunking_2track/chunking_only_2track_all_chunks.csv"),
    Path("C:/rag_backend_docling/chunking_only_2track_all_chunks.csv"),
    Path.home() / "Desktop/ai-rag-poc/backend_docling/chunking_only_2track_all_chunks.csv",
]

EVAL_QUESTIONS = [
    {"qid": "Q01", "유형": "규정/포트보안", "question": "노트북 2번과 3번에서 허용되는 인바운드 포트 번호와 보안 통제 수칙은 무엇인가요?", "target_doc": "01_사내_보안_및_인프라_운영규정", "keywords": ["8000", "11434", "5432"]},
    {"qid": "Q02", "유형": "규정/단서예외", "question": "관리자 계정(admin1) 로그인 잠금 해제 조건과 동일 문서 중복 분석 요청 시 차단 상태 코드는 무엇인가요?", "target_doc": "01_사내_보안_및_인프라_운영규정", "keywords": ["정보보안팀장", "409"]},
    {"qid": "Q03", "유형": "병합표/여과집진", "question": "여과집진시설(백필터)에 부착해야 하는 측정기기와 설치 기준은 무엇인가요?", "target_doc": "02_대기오염_방지시설_측정기기_부착기준_편람", "keywords": ["여과집진", "차압"]},
    {"qid": "Q04", "유형": "병합표/4종특례", "question": "4종 및 5종 사업장의 측정기기 부착 면제 또는 특례 기준은 어떻게 되나요?", "target_doc": "02_대기오염_방지시설_측정기기_부착기준_편람", "keywords": ["4종", "면제"]},
    {"qid": "Q05", "유형": "2단본문/VRAM방어", "question": "8GB VRAM 환경에서 OOM 메모리 초과를 방지하기 위한 모델 운영 및 락 제어 방식은 무엇인가요?", "target_doc": "03_2026년_AI_RAG_기술검토_및_성능비교_보고서", "keywords": ["8GB", "VRAM"]},
    {"qid": "Q06", "유형": "2단표/Docling성능", "question": "Docling 파서의 표 추출 구조 보존 성능과 처리 시간 비교 결과는 어떻게 되나요?", "target_doc": "03_2026년_AI_RAG_기술검토_및_성능비교_보고서", "keywords": ["Docling", "표"]},
    {"qid": "Q07", "유형": "스캔OCR/차압실측", "question": "현장 설비 점검일지에서 여과집진기 차압 실측값과 기준 초과 여부는 어떻게 기록되어 있나요?", "target_doc": "04_현장설비_점검일지_및_스캔문서_OCR테스트", "keywords": ["118"]},
    {"qid": "Q08", "유형": "스캔OCR/점검소견", "question": "현장 설비 점검일지의 종합 점검 소견 및 조치 권고 사항은 무엇인가요?", "target_doc": "04_현장설비_점검일지_및_스캔문서_OCR테스트", "keywords": ["점검", "조치"]},
    {"qid": "Q09", "유형": "연속표/오류코드", "question": "장애대응 매뉴얼의 오류 코드표에서 WinError 10054 또는 CUDA OOM 발생 시 조치 방법은 무엇인가요?", "target_doc": "05_사내_장애대응_매뉴얼_및_연속표_FAQ", "keywords": ["10054", "OOM"]},
    {"qid": "Q10", "유형": "FAQ/다중문서교차", "question": "시스템 전체 장애 대응 FAQ에서 DB 연결 실패 및 OCR 경고 발생 시 권장 대응 절차는 무엇인가요?", "target_doc": "05_사내_장애대응_매뉴얼_및_연속표_FAQ", "keywords": ["DB", "OCR"]},
]


def find_chunk_csv() -> Path:
    for p in CANDIDATE_CHUNK_CSVS:
        if p.exists():
            return p
    raise FileNotFoundError("chunking_only_2track_all_chunks.csv 파일을 찾을 수 없습니다.")


def merge_short_chunks(df_sub: pd.DataFrame, min_chars: int = 120) -> tuple[pd.DataFrame, list[dict]]:
    """같은 문서 내에서 min_chars 미만 짧은 조각을 바로 다음 본문 조각 앞에 합침"""
    merged_rows = []
    merged_logs = []

    for doc_name, group in df_sub.groupby("문서명", sort=False):
        group = group.sort_values("청크번호").reset_index(drop=True)
        pending_texts = []
        pending_nums = []

        for _, r in group.iterrows():
            txt = str(r["청크_본문"]).strip()
            cnum = int(r["청크번호"])

            if len(txt) < min_chars:
                pending_texts.append(txt)
                pending_nums.append(cnum)
            else:
                if pending_texts:
                    combined = "\n".join(pending_texts + [txt])
                    merged_logs.append(
                        {
                            "문서명": doc_name,
                            "합쳐진_조각번호": f"{pending_nums} -> #{cnum} 앞에 결합",
                            "원래_짧은조각_글자수": sum(len(x) for x in pending_texts),
                            "합쳐진_짧은조각_내용": " / ".join(pending_texts)[:70],
                        }
                    )
                    pending_texts, pending_nums = [], []
                else:
                    combined = txt

                merged_rows.append({"문서명": doc_name, "순수_본문": combined})

        # 문서 맨 끝 조각이 짧아서 남은 경우 직전 조각 뒤에 붙임
        if pending_texts and merged_rows and merged_rows[-1]["문서명"] == doc_name:
            merged_rows[-1]["순수_본문"] += "\n" + "\n".join(pending_texts)
            merged_logs.append(
                {
                    "문서명": doc_name,
                    "합쳐진_조각번호": f"{pending_nums} -> 마지막 조각 뒤에 결합",
                    "원래_짧은조각_글자수": sum(len(x) for x in pending_texts),
                    "합쳐진_짧은조각_내용": " / ".join(pending_texts)[:70],
                }
            )

    return pd.DataFrame(merged_rows), merged_logs


def check_hit(texts: list[str], keywords: list[str]) -> bool:
    joined = "\n".join(texts).lower()
    if all(k.lower() in joined for k in keywords):
        return True
    if "118" in keywords and "118" in joined:
        return True
    return False


def evaluate_set(label: str, df_chunks: pd.DataFrame, model: SentenceTransformer, q_vecs: np.ndarray) -> pd.DataFrame:
    inputs = ("[문서: " + df_chunks["문서명"] + "]\n" + df_chunks["순수_본문"]).tolist()
    doc_vecs = model.encode(inputs, batch_size=8, normalize_embeddings=True, show_progress_bar=False)
    doc_vecs = np.asarray(doc_vecs, dtype=np.float32)

    sim_mat = np.matmul(q_vecs, doc_vecs.T)
    docs = df_chunks["문서명"].tolist()
    contents = df_chunks["순수_본문"].tolist()

    rows = []
    for qi, q in enumerate(EVAL_QUESTIONS):
        sims = sim_mat[qi]
        rank_idx = np.argsort(-sims)
        top1_i = int(rank_idx[0])
        top3_i = [int(x) for x in rank_idx[:3]]

        doc_hit1 = int(docs[top1_i] == q["target_doc"])
        kw_hit1 = int(doc_hit1 == 1 and check_hit([contents[top1_i]], q["keywords"]))
        top3_target = [contents[i] for i in top3_i if docs[i] == q["target_doc"]]
        kw_hit3 = int(len(top3_target) > 0 and check_hit(top3_target, q["keywords"]))

        target_s = max([float(sims[i]) for i, d in enumerate(docs) if d == q["target_doc"]])
        other_s = max([float(sims[i]) for i, d in enumerate(docs) if d != q["target_doc"]])

        rows.append(
            {
                "실험구분": label,
                "질문ID": q["qid"],
                "질문유형": q["유형"],
                "문서적중": "O" if doc_hit1 else "X",
                "1등근거포함": "O" if kw_hit1 else "X",
                "3등내포함": "O" if kw_hit3 else "X",
                "1등_유사도": round(float(sims[top1_i]), 4),
                "정답_오답_점수차": round(target_s - other_s, 4),
                "1등_조각_글자수": len(contents[top1_i]),
                "1등_조각_미리보기": contents[top1_i][:65].replace("\n", " "),
            }
        )
    return pd.DataFrame(rows)


def main():
    csv_path = find_chunk_csv()
    df_all = pd.read_csv(csv_path)
    if "파싱_트랙" in df_all.columns:
        df_all = df_all[df_all["파싱_트랙"] == "Track1_Docling"].copy()

    df_sub = df_all[df_all["청킹_도구_전략"] == "6_Docling_HybridChunker"].copy().reset_index(drop=True)

    df_before = pd.DataFrame({"문서명": df_sub["문서명"], "순수_본문": df_sub["청크_본문"].astype(str)})
    df_after, merge_logs = merge_short_chunks(df_sub, min_chars=120)

    print("=" * 90)
    print(f"[실습 1] 120자 미만 짧은 조각 합치기 결과: 전체 조각 수 {len(df_before)}개 -> {len(df_after)}개로 정리")
    print("=" * 90)
    print("▶ 실제로 합쳐진 짧은 표지/제목 조각 목록:")
    print(pd.DataFrame(merge_logs).to_string(index=False))

    print("\n▶ KURE-v1 모델로 합치기 전 vs 후 점수 비교 중...")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer("nlpai-lab/KURE-v1", device=device)
    if device == "cuda":
        model.half()

    q_vecs = model.encode([q["question"] for q in EVAL_QUESTIONS], normalize_embeddings=True, show_progress_bar=False)
    q_vecs = np.asarray(q_vecs, dtype=np.float32)

    res_before = evaluate_set("1_기존(병합안함)", df_before, model, q_vecs)
    res_after = evaluate_set("2_개선(120자미만합침)", df_after, model, q_vecs)

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    df_comp = pd.concat([res_before, res_after], ignore_index=True)
    out_csv = OUTPUT_DIR / "exp01_merge_short_result.csv"
    df_comp.to_csv(out_csv, index=False, encoding="utf-8-sig")

    print("\n" + "=" * 90)
    print("▶ [핵심 비교] 문항별 1등 검색 결과 변화 (기존 vs 120자 미만 합침)")
    print("=" * 90)
    piv = df_before[["질문ID", "질문유형", "1등근거포함", "3등내포함", "1등_유사도", "1등_조각_글자수", "1등_조각_미리보기"]].merge(
        res_after[["질문ID", "1등근거포함", "3등내포함", "1등_유사도", "1등_조각_글자수", "1등_조각_미리보기"]],
        on="질문ID",
        suffixes=("_기존", "_개선"),
    )
    print(piv.to_string(index=False))
    print(f"\n저장 완료: {out_csv}")


if __name__ == "__main__":
    main()