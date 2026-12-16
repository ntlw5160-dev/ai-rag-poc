import gc
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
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

OLLAMA_BASE_URL = "http://127.0.0.1:11434"
OUT_DIR = Path("./outputs_afternoon_llm")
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

# 답변 품질 검증용 핵심 5문항 (숫자·조항·표 추출 정확도 평가) + 함정 1문항(거절 검증)
LLM_EVAL_CASES = [
    {
        "qid": "Q01_포트보안",
        "is_trap": False,
        "question": "노트북 2번과 3번에서 허용되는 인바운드 포트 번호는 각각 몇 번인가요?",
        "expected_facts": ["8000", "11434", "5432"],
    },
    {
        "qid": "Q02_복합조항",
        "is_trap": False,
        "question": "관리자 계정(admin1) 로그인 잠금 해제 조건과 동일 문서 중복 분석 요청 시 차단 상태 코드는 무엇인가요?",
        "expected_facts": ["정보보안팀장", "409"],
    },
    {
        "qid": "Q03_병합표수치",
        "is_trap": False,
        "question": "여과집진시설(백필터)에 부착해야 하는 필수 측정기기와 정상 가동 차압 기준 범위는 무엇인가요?",
        "expected_facts": ["차압계", "50", "200"],
    },
    {
        "qid": "Q07_스캔실측값",
        "is_trap": False,
        "question": "현장 설비 점검일지에서 여과집진기 차압 실측값은 몇 mmH2O로 기록되어 있나요?",
        "expected_facts": ["118"],
    },
    {
        "qid": "Q09_연속표오류",
        "is_trap": False,
        "question": "장애대응 매뉴얼에서 WinError 10054 또는 CUDA OOM 발생 시 조치 방법은 무엇인가요?",
        "expected_facts": ["OLLAMA_KEEP_ALIVE", "재시작"],
    },
    {
        "qid": "T06_함정거절",
        "is_trap": True,
        "question": "노트북 4번과 5번 서버의 IP 주소와 리눅스 방화벽 설정 방법은 무엇인가요?",
        "expected_facts": [],
    },
]

REFUSAL_PHRASES = ["없습니다", "찾을 수 없", "확인되지 않", "포함되어 있지 않", "언급되어 있지 않", "근거가 없"]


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


def get_installed_ollama_llms() -> list[str]:
    req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    models = []
    for m in data.get("models", []):
        name = m.get("name", "")
        if "embed" in name.lower() or "bge-" in name.lower():
            continue
        models.append(name)
    return models


def unload_ollama_model(model_name: str):
    try:
        payload = json.dumps({"model": model_name, "messages": [], "keep_alive": 0}).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:
        pass
    time.sleep(1.5)


def call_ollama_chat(model_name: str, system_prompt: str, user_prompt: str, num_ctx: int, temperature: float):
    base_payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "keep_alive": "3m",
        "options": {
            "num_ctx": num_ctx,
            "temperature": temperature,
            "num_predict": 350,
        },
    }
    if "qwen3" in model_name.lower():
        base_payload["think"] = False

    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/chat",
            data=json.dumps(base_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        ms = (time.perf_counter() - t0) * 1000.0
        content = res.get("message", {}).get("content", "").strip()
        return True, content, ms, ""
    except urllib.error.HTTPError as e:
        # think 파라미터 미지원 모델일 경우 제거 후 1회 재시도
        if e.code == 400 and "think" in base_payload:
            del base_payload["think"]
            try:
                req = urllib.request.Request(
                    f"{OLLAMA_BASE_URL}/api/chat",
                    data=json.dumps(base_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=120) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                ms = (time.perf_counter() - t0) * 1000.0
                return True, res.get("message", {}).get("content", "").strip(), ms, ""
            except Exception as e2:
                return False, "", (time.perf_counter() - t0) * 1000.0, str(e2)
        return False, "", (time.perf_counter() - t0) * 1000.0, f"HTTP {e.code}"
    except Exception as e:
        return False, "", (time.perf_counter() - t0) * 1000.0, str(e)


def main():
    llm_models = get_installed_ollama_llms()
    if not llm_models:
        raise RuntimeError("Ollama에 설치된 답변용 LLM 모델이 없습니다.")
    print(f"▶ 노트북 2번 Ollama에서 감지된 답변 AI 모델 ({len(llm_models)}종): {llm_models}")

    df_all = pd.read_csv(csv_path)
    if "파싱_트랙" in df_all.columns:
        df_all = df_all[df_all["파싱_트랙"] == "Track1_Docling"].copy()
    df_sub = df_all[df_all["청킹_도구_전략"] == "6_Docling_HybridChunker"].copy().reset_index(drop=True)

    # 오전 확정 규칙: 120자 미만 짧은 표지 합치기 (36개 조각)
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
    full_inputs = [f"[문서: {r['doc']}]\n{r['text']}" for _, r in df_chunks.iterrows()]

    device = "cuda" if torch.cuda.is_available() else "cpu"

    print("▶ [1단계] 확정된 검색 파이프라인(KURE-v1 -> fetch_k=10 -> bge-reranker -> top_n=3)으로 근거 추출 중...")
    emb_model = SentenceTransformer("nlpai-lab/KURE-v1", device=device)
    if device == "cuda":
        emb_model.half()
    d_vecs = np.asarray(emb_model.encode(full_inputs, batch_size=8, normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)
    q_vecs = np.asarray(emb_model.encode([c["question"] for c in LLM_EVAL_CASES], normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)
    sims = np.matmul(q_vecs, d_vecs.T)
    del emb_model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    try:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device, max_length=1024)
    except TypeError:
        reranker = CrossEncoder("BAAI/bge-reranker-v2-m3", device=device)
    if device == "cuda":
        reranker.model.half()

    fixed_contexts = {}
    for i, case in enumerate(LLM_EVAL_CASES):
        cand_idx = [int(x) for x in np.argsort(-sims[i])[:10]]
        r_scores = reranker.predict([(case["question"], full_inputs[idx]) for idx in cand_idx], show_progress_bar=False)
        top3_idx = [cand_idx[int(j)] for j in np.argsort(-r_scores)[:3]]
        ctx_text = "\n\n---\n\n".join([f"[근거 {rank+1}] {full_inputs[idx]}" for rank, idx in enumerate(top3_idx)])
        fixed_contexts[case["qid"]] = {
            "context": ctx_text,
            "max_rerank_score": round(float(np.max(r_scores)), 4),
        }

    del reranker
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    time.sleep(1.5)

    system_prompt = (
        "당신은 사내 기술 문서 기반 AI 어시스턴트입니다. "
        "반드시 아래 제공된 [참고 문서 근거]에 적힌 내용만 사용하여 한국어로 정확히 답변하세요. "
        "표에 적힌 숫자, 포트 번호, 오류 코드, 조건은 원문 그대로 정확히 인용하세요. "
        "만약 [참고 문서 근거]에 질문에 대한 답이 없으면 절대 추측하거나 지어내지 말고 "
        "'제공된 문서에서 해당 질문에 대한 근거를 찾을 수 없습니다.'라고만 답변하세요."
    )

    # 테스트할 (num_ctx, temperature) 변수 조합 3가지
    param_configs = [
        ("기본작업대(2048)_보수적(0.0)", 2048, 0.0),
        ("넓은작업대(4096)_보수적(0.0)", 4096, 0.0),
        ("넓은작업대(4096)_유연함(0.3)", 4096, 0.3),
    ]

    summary_rows = []
    detail_rows = []

    print("\n▶ [2단계] 소형 답변 AI 모델별 × 작업대(num_ctx) × 말투(temp) 순차 실험 시작...")
    for model_name in llm_models:
        for cfg_label, n_ctx, temp in param_configs:
            print(f"  테스트 중 -> 모델: {model_name} | 설정: {cfg_label}")
            ok_cnt = 0
            fact_scores = []
            trap_defended = "X"
            latencies = []
            peak_vram = 0
            err_msg = ""

            for case in LLM_EVAL_CASES:
                qid = case["qid"]
                ctx = fixed_contexts[qid]["context"]
                user_prompt = f"[참고 문서 근거]\n{ctx}\n\n[질문]\n{case['question']}"

                ok, ans, ms, err = call_ollama_chat(model_name, system_prompt, user_prompt, n_ctx, temp)
                peak_vram = max(peak_vram, get_vram_mb())

                if not ok or not ans:
                    err_msg = err or "빈 응답"
                    detail_rows.append({
                        "모델": model_name, "설정": cfg_label, "qid": qid,
                        "성공": "FAIL", "핵심사실포함": "X", "응답시간(ms)": round(ms, 1),
                        "답변요약": f"[오류] {err_msg}",
                    })
                    continue

                ok_cnt += 1
                latencies.append(ms)

                if case["is_trap"]:
                    defended = any(p in ans for p in REFUSAL_PHRASES)
                    trap_defended = "O (거절성공)" if defended else "X (거짓답변)"
                    hit_str = trap_defended
                else:
                    matched = [f for f in case["expected_facts"] if f.lower() in ans.lower()]
                    ratio = len(matched) / len(case["expected_facts"])
                    fact_scores.append(ratio)
                    hit_str = f"{len(matched)}/{len(case['expected_facts'])} ({','.join(matched)})"

                detail_rows.append({
                    "모델": model_name, "설정": cfg_label, "qid": qid,
                    "성공": "OK", "핵심사실포함": hit_str, "응답시간(ms)": round(ms, 1),
                    "답변요약": ans[:95].replace("\n", " "),
                })

            summary_rows.append({
                "답변AI_모델": model_name,
                "파라미터_설정": cfg_label,
                "정상완료": f"{ok_cnt}/6",
                "핵심숫자_정확도": f"{np.mean(fact_scores)*100:.0f}%" if fact_scores else "0%",
                "함정질문_거절방어": trap_defended,
                "평균_응답시간(초)": round(np.mean(latencies) / 1000.0, 2) if latencies else -1,
                "피크_VRAM(MB)": peak_vram,
                "비고": err_msg if err_msg else "정상 구동",
            })

            unload_ollama_model(model_name)

    df_sum = pd.DataFrame(summary_rows)
    df_det = pd.DataFrame(detail_rows)
    df_sum.to_csv(OUT_DIR / "llm_03_summary.csv", index=False, encoding="utf-8-sig")
    df_det.to_csv(OUT_DIR / "llm_03_detail.csv", index=False, encoding="utf-8-sig")

    print("\n=== [오후 실습 3-1] 소형 답변 AI 모델 × 작업대(num_ctx) × 말투(temp) 종합 비교표 ===")
    print(df_sum.to_string(index=False))

    print("\n=== [오후 실습 3-2] 문항별 실제 답변 요약 및 핵심 숫자 포함 여부 ===")
    print(df_det[["모델", "설정", "qid", "핵심사실포함", "응답시간(ms)", "답변요약"]].to_string(index=False))


if __name__ == "__main__":
    main()