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
from transformers import AutoModelForCausalLM, AutoTokenizer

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

# 답변 품질 검증용 핵심 5문항 (숫자·조항·표 추출 정확도) + 함정 1문항 (거절 방어)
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

# 트랙 B: Ollama 없이 파이썬(HuggingFace transformers)으로 직접 구동할 모델 후보 (8GB VRAM 안전 체급)
HF_DIRECT_MODELS = [
    ("Qwen/Qwen2.5-1.5B-Instruct", False),
    ("LGAI-EXAONE/EXAONE-3.5-2.4B-Instruct", True),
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


def get_installed_ollama_llms() -> list[str]:
    try:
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
    except Exception as e:
        print(f"  [안내] Ollama 목록 조회 생략({e})")
        return []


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
            "num_predict": 320,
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


def evaluate_answer(case: dict, ans: str):
    if case["is_trap"]:
        defended = any(p in ans for p in REFUSAL_PHRASES)
        return ("O (거절성공)" if defended else "X (거짓답변)"), defended, None
    matched = [f for f in case["expected_facts"] if f.lower() in ans.lower()]
    ratio = len(matched) / len(case["expected_facts"])
    hit_str = f"{len(matched)}/{len(case['expected_facts'])} ({','.join(matched)})"
    return hit_str, None, ratio


def main():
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

    print("▶ [사전 준비] 확정된 검색 파이프라인(KURE-v1 -> fetch_k=10 -> bge-reranker -> top_n=3)으로 근거 추출 중...")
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
        fixed_contexts[case["qid"]] = ctx_text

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

    summary_rows = []
    detail_rows = []

    # ==========================================================================
    # 트랙 A: Ollama 서버 환경 모델 테스트
    # ==========================================================================
    ollama_models = get_installed_ollama_llms()
    print(f"\n▶ [트랙 A] Ollama 서버 방식 모델 ({len(ollama_models)}종): {ollama_models}")

    ollama_configs = [
        ("작업대2048_보수적(0.0)", 2048, 0.0),
        ("작업대4096_보수적(0.0)", 4096, 0.0),
        ("작업대4096_유연함(0.3)", 4096, 0.3),
    ]

    for model_name in ollama_models:
        for cfg_label, n_ctx, temp in ollama_configs:
            print(f"  [Ollama] 테스트 중 -> {model_name} | {cfg_label}")
            ok_cnt, fact_scores, latencies, peak_vram, err_msg = 0, [], [], 0, ""
            trap_defended = "X"

            for case in LLM_EVAL_CASES:
                qid = case["qid"]
                user_prompt = f"[참고 문서 근거]\n{fixed_contexts[qid]}\n\n[질문]\n{case['question']}"
                ok, ans, ms, err = call_ollama_chat(model_name, system_prompt, user_prompt, n_ctx, temp)
                peak_vram = max(peak_vram, get_vram_mb())

                if not ok or not ans:
                    err_msg = err or "빈 응답"
                    detail_rows.append({
                        "구동방식": "1_Ollama_서버방식", "모델": model_name, "설정": cfg_label, "qid": qid,
                        "성공": "FAIL", "핵심사실포함": "X", "응답시간(ms)": round(ms, 1),
                        "답변요약": f"[오류] {err_msg}",
                    })
                    continue

                ok_cnt += 1
                latencies.append(ms)
                hit_str, defended, ratio = evaluate_answer(case, ans)
                if defended is not None:
                    trap_defended = hit_str
                if ratio is not None:
                    fact_scores.append(ratio)

                detail_rows.append({
                    "구동방식": "1_Ollama_서버방식", "모델": model_name, "설정": cfg_label, "qid": qid,
                    "성공": "OK", "핵심사실포함": hit_str, "응답시간(ms)": round(ms, 1),
                    "답변요약": ans[:85].replace("\n", " "),
                })

            summary_rows.append({
                "구동방식": "1_Ollama_서버방식",
                "답변AI_모델": model_name,
                "파라미터_설정": cfg_label,
                "정상완료": f"{ok_cnt}/6",
                "핵심숫자_정확도": f"{np.mean(fact_scores)*100:.0f}%" if fact_scores else "0%",
                "함정질문_거절방어": trap_defended,
                "평균_응답시간(초)": round(np.mean(latencies) / 1000.0, 2) if latencies else -1,
                "피크_VRAM(MB)": peak_vram,
                "상태비고": err_msg if err_msg else "정상 구동",
            })
            unload_ollama_model(model_name)

    # ==========================================================================
    # 트랙 B: Ollama 없이 파이썬(HuggingFace transformers) 직접 구동 테스트
    # ==========================================================================
    print(f"\n▶ [트랙 B] Ollama 없는 순수 파이썬 직접 구동 테스트 ({len(HF_DIRECT_MODELS)}종)...")
    hf_configs = [
        ("직접구동_보수적(0.0)", 0.0),
        ("직접구동_유연함(0.3)", 0.3),
    ]

    for hf_id, need_trust in HF_DIRECT_MODELS:
        short_name = hf_id.split("/")[-1]
        print(f"\n  [Python 직접구동] 모델 로딩 중: {hf_id} (첫 실행 시 다운로드 소요)")
        try:
            tokenizer = AutoTokenizer.from_pretrained(hf_id, trust_remote_code=need_trust)
            hf_model = AutoModelForCausalLM.from_pretrained(
                hf_id,
                torch_dtype=torch.float16 if device == "cuda" else torch.float32,
                trust_remote_code=need_trust,
            ).to(device)
            hf_model.eval()
        except Exception as load_err:
            print(f"  [경고] {short_name} 로딩 실패(메모리 또는 네트워크 이슈): {load_err}")
            summary_rows.append({
                "구동방식": "2_Python_직접구동(Ollama미사용)",
                "답변AI_모델": short_name,
                "파라미터_설정": "로딩실패",
                "정상완료": "0/6",
                "핵심숫자_정확도": "0%",
                "함정질문_거절방어": "X",
                "평균_응답시간(초)": -1,
                "피크_VRAM(MB)": get_vram_mb(),
                "상태비고": str(load_err)[:60],
            })
            continue

        for cfg_label, temp in hf_configs:
            print(f"  [Python 직접구동] 테스트 중 -> {short_name} | {cfg_label}")
            ok_cnt, fact_scores, latencies, peak_vram, err_msg = 0, [], [], 0, ""
            trap_defended = "X"

            for case in LLM_EVAL_CASES:
                qid = case["qid"]
                user_prompt = f"[참고 문서 근거]\n{fixed_contexts[qid]}\n\n[질문]\n{case['question']}"
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ]
                t0 = time.perf_counter()
                try:
                    prompt_str = tokenizer.apply_chat_template(
                        messages, tokenize=False, add_generation_prompt=True
                    )
                    inputs = tokenizer(prompt_str, return_tensors="pt").to(device)
                    input_len = inputs["input_ids"].shape[1]

                    gen_kwargs = {
                        "max_new_tokens": 280,
                        "pad_token_id": tokenizer.eos_token_id,
                    }
                    if temp <= 0.01:
                        gen_kwargs["do_sample"] = False
                    else:
                        gen_kwargs["do_sample"] = True
                        gen_kwargs["temperature"] = temp

                    with torch.no_grad():
                        out_ids = hf_model.generate(**inputs, **gen_kwargs)

                    new_tokens = out_ids[0][input_len:]
                    ans = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
                    ms = (time.perf_counter() - t0) * 1000.0
                    peak_vram = max(peak_vram, get_vram_mb())

                    if not ans:
                        raise RuntimeError("빈 응답 반환")

                    ok_cnt += 1
                    latencies.append(ms)
                    hit_str, defended, ratio = evaluate_answer(case, ans)
                    if defended is not None:
                        trap_defended = hit_str
                    if ratio is not None:
                        fact_scores.append(ratio)

                    detail_rows.append({
                        "구동방식": "2_Python_직접구동(Ollama미사용)", "모델": short_name, "설정": cfg_label, "qid": qid,
                        "성공": "OK", "핵심사실포함": hit_str, "응답시간(ms)": round(ms, 1),
                        "답변요약": ans[:85].replace("\n", " "),
                    })
                except Exception as gen_err:
                    ms = (time.perf_counter() - t0) * 1000.0
                    err_msg = str(gen_err)[:60]
                    detail_rows.append({
                        "구동방식": "2_Python_직접구동(Ollama미사용)", "모델": short_name, "설정": cfg_label, "qid": qid,
                        "성공": "FAIL", "핵심사실포함": "X", "응답시간(ms)": round(ms, 1),
                        "답변요약": f"[오류] {err_msg}",
                    })

            summary_rows.append({
                "구동방식": "2_Python_직접구동(Ollama미사용)",
                "답변AI_모델": short_name,
                "파라미터_설정": cfg_label,
                "정상완료": f"{ok_cnt}/6",
                "핵심숫자_정확도": f"{np.mean(fact_scores)*100:.0f}%" if fact_scores else "0%",
                "함정질문_거절방어": trap_defended,
                "평균_응답시간(초)": round(np.mean(latencies) / 1000.0, 2) if latencies else -1,
                "피크_VRAM(MB)": peak_vram,
                "상태비고": err_msg if err_msg else "정상 구동",
            })

        del hf_model, tokenizer
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        time.sleep(1.5)

    df_sum = pd.DataFrame(summary_rows)
    df_det = pd.DataFrame(detail_rows)
    df_sum.to_csv(OUT_DIR / "llm_03_summary.csv", index=False, encoding="utf-8-sig")
    df_det.to_csv(OUT_DIR / "llm_03_detail.csv", index=False, encoding="utf-8-sig")

    print("\n=== [오후 실습 3-1] Ollama 방식 vs Python 직접구동(Ollama 미사용) 종합 비교표 ===")
    print(df_sum.to_string(index=False))

    print("\n=== [오후 실습 3-2] 문항별 실제 답변 요약 및 핵심 숫자 포함 여부 ===")
    print(df_det[["구동방식", "모델", "설정", "qid", "핵심사실포함", "응답시간(ms)", "답변요약"]].to_string(index=False))


if __name__ == "__main__":
    main()