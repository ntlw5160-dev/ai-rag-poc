# -*- coding: utf-8 -*-
"""
AI RAG 문서 분석 시스템 — Streamlit UI (v3.2 디자인 리뉴얼)

- 실행 위치: 노트북 3번 (http://10.11.11.13:8501)
- 연동 대상: 노트북 2번 FastAPI (http://10.11.11.12:8000, API Base: /api/v1)
- 화면: SCR-01 로그인/서버 상태, SCR-02 문서 저장소, SCR-03 분석 요청, SCR-04 결과 조회,
        SCR-05 RAG 질문, SCR-06 버전 비교
- 폐쇄망 원칙: 외부 CDN / 웹 폰트를 사용하지 않는다 (시스템 폰트만 지정).
"""
from __future__ import annotations

import html
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
import streamlit as st

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

# ============================================================
# 환경 설정
# ============================================================
API_BASE_URL = os.getenv("API_BASE_URL", "http://10.11.11.12:8000/api/v1").rstrip("/")
HEALTH_URL = os.getenv("HEALTH_URL", "http://10.11.11.12:8000/health")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", r"C:\rag_uploads"))

MAX_FILE_BYTES = 50 * 1024 * 1024
T_HEALTH = 15  # GET /health
T_LOGIN = 20  # POST /auth/login
T_ASK = 240  # POST /rag/ask
HEALTH_TTL = 20  # 헬스체크 캐시(초)

# 표시용 기본 모델 스펙 (health 응답에 값이 있으면 그 값을 우선 사용)
DEF_EMB, DEF_RERANK, DEF_LLM = "nlpai-lab/KURE-v1", "BAAI/bge-reranker-v2-m3", "qwen3:8b"
DEF_T1, DEF_T2 = 0.55, 0.30

MENUS = ["1. 문서 저장소", "2. 분석 요청", "3. 결과 조회", "4. RAG 질문", "5. 버전 비교"]
M_DOCS, M_JOB, M_RESULT, M_RAG, M_CMP = MENUS

STEPS = [
    ("PARSING", "파싱", "0~40%"),
    ("OCR", "OCR", "40~60%"),
    ("CHUNKING", "청킹", "60~75%"),
    ("EMBEDDING", "임베딩", "75~92%"),
    ("SAVING", "DB 저장", "92~100%"),
]
ACTIVE_STATUS = ("QUEUED", "PROCESSING")

# 화면설계서 v3.2 「06_컴포넌트_메시지정의」 원문
MSG_AUTH_001 = "아이디 또는 비밀번호가 올바르지 않거나 비활성화된 계정입니다."
MSG_AUTH_002 = "로그인이 필요하거나 세션이 만료되었습니다. 다시 로그인해 주세요."
MSG_SYS_001 = "AI 서버(노트북 2) 또는 DB에 연결할 수 없습니다. 서버 상태를 확인해 주세요."
MSG_DOC_001 = "50MB 이하의 정상 PDF 파일만 업로드할 수 있습니다."
MSG_DOC_002 = "이미 등록된 동일한 문서입니다. 기존 문서를 이용해 주세요."
MSG_DOC_003 = "문서 업로드가 완료되었습니다. (총 {page_count}쪽)"
MSG_DOC_004 = "현재 분석 대기 또는 처리 중인 문서는 삭제할 수 없습니다."
MSG_JOB_001 = "해당 문서는 이미 분석이 진행 중입니다."
MSG_JOB_002 = "GPU(8GB)가 다른 작업을 처리 중입니다. 순서대로 자동 시작됩니다."
MSG_JOB_003 = "분석 중 [{error_step}] 단계에서 오류가 발생했습니다: {error_message}"
MSG_JOB_004 = "사용자 요청으로 분석 작업이 중단되었습니다."
MSG_RSLT_001 = "완료된 분석 결과가 없습니다. [분석 요청] 메뉴에서 먼저 분석을 실행해 주세요."
MSG_RSLT_002 = "비교할 결과가 부족합니다. 청킹 옵션을 바꿔 한 번 더 분석해 주세요."
MSG_RSLT_003 = "OCR 인식률이 낮거나 텍스트가 비어 있는 페이지가 {n}건 감지되었습니다. (대상: p.{pages}) 필터로 원문을 확인해 주세요."
MSG_RAG_001 = "질문을 입력해 주세요."
MSG_RAG_002 = "로컬 LLM(Ollama) 응답에 실패했습니다. 노트북 2 상태를 확인 후 다시 시도해 주세요."
MSG_RAG_003 = "업로드된 문서에서 해당 질문에 대한 근거를 찾을 수 없습니다."

EX_GOOD = "여과집진시설에 부착해야 하는 측정기기와 설치 기준은 무엇인가요?"
EX_TRAP = "삼성전자의 올해 영업이익과 내년 주가 전망을 알려주세요."

st.set_page_config(
    page_title="AI RAG 문서 분석 시스템",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================
# 디자인 시스템 (GUIDE 토큰) — 외부 CDN/웹 폰트 없음
# ============================================================
CSS = """
<style>
:root{--navy:#1B365D;--navy2:#132744;--blue:#2563EB;--blue-h:#1D4ED8;--bg:#F4F6FB;--card:#FFFFFF;
--line:#E2E8F0;--ink:#0F172A;--mute:#64748B;--green:#16A34A;--amber:#D97706;--red:#DC2626;}
.stApp{background:var(--bg);color:var(--ink);
font-family:"Pretendard","Noto Sans KR","Malgun Gothic",sans-serif;}
.stApp p,.stApp label,.stApp input,.stApp textarea,.stApp button,.stApp li,.stApp td,.stApp th{
font-family:"Pretendard","Noto Sans KR","Malgun Gothic",sans-serif;}
.stApp code,.stApp pre{font-family:Consolas,"Malgun Gothic",monospace;}
header[data-testid="stHeader"]{background:transparent;}
footer{visibility:hidden;}
.block-container{padding-top:1.3rem;padding-bottom:3rem;max-width:1320px;}

/* 사이드바 */
section[data-testid="stSidebar"]{background:linear-gradient(180deg,#1B365D 0%,#132744 100%);}
section[data-testid="stSidebar"] .block-container{padding-top:1rem;}
section[data-testid="stSidebar"] p,section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] label,section[data-testid="stSidebar"] div{color:#E2E8F0;}
.sb-brand{padding:6px 4px 14px 4px;}
.sb-brand .t1{font-size:22px;font-weight:800;color:#fff;letter-spacing:.5px;}
.sb-brand .t2{font-size:13px;color:#A9BCD8;margin-top:2px;}
.sb-label{font-size:11px;letter-spacing:.6px;color:#8FA5C6;margin:14px 0 6px 2px;text-transform:uppercase;}
.sb-parser{display:flex;align-items:center;justify-content:space-between;background:rgba(255,255,255,.08);
border:1px solid rgba(255,255,255,.14);border-radius:10px;padding:8px 12px;font-size:12px;color:#CBD8EC;}
.sb-parser b{background:#fff;color:#1B365D;border-radius:999px;padding:2px 10px;font-size:11px;font-weight:800;}
section[data-testid="stSidebar"] div[role="radiogroup"]{gap:6px;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label{background:transparent;border-radius:999px;
padding:9px 14px;margin:0;width:100%;cursor:pointer;transition:background .15s;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover{background:rgba(255,255,255,.10);}
section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child{display:none;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label p{font-size:14px;color:#DCE6F5;margin:0;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked){background:#FFFFFF;}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p,
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) div{color:#1B365D !important;font-weight:800;}
.sb-dots{background:rgba(255,255,255,.06);border-radius:10px;padding:8px 12px;}
.sb-dot{display:flex;align-items:center;gap:8px;font-size:12px;color:#CBD8EC;padding:3px 0;}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;}
.dot.ok{background:#22C55E;box-shadow:0 0 0 3px rgba(34,197,94,.25);}
.dot.err{background:#EF4444;box-shadow:0 0 0 3px rgba(239,68,68,.25);}
.sb-user{background:rgba(255,255,255,.08);border-radius:10px;padding:10px 12px;margin-top:6px;}
.sb-user .n{color:#fff;font-weight:700;font-size:14px;}
.sb-user .r{color:#A9BCD8;font-size:12px;margin-top:2px;}
section[data-testid="stSidebar"] .stButton button{background:rgba(255,255,255,.10);color:#fff;
border:1px solid rgba(255,255,255,.22);border-radius:10px;}
section[data-testid="stSidebar"] .stButton button:hover{background:rgba(255,255,255,.20);color:#fff;border-color:#fff;}

/* 상단 Topbar */
.topbar{display:flex;align-items:center;justify-content:space-between;background:var(--card);
border:1px solid var(--line);border-radius:14px;padding:12px 18px;margin-bottom:16px;}
.crumb{font-size:14px;color:var(--mute);}
.crumb b{color:var(--ink);font-weight:800;}

/* 배지 */
.badge{display:inline-block;border-radius:999px;padding:3px 11px;font-size:12px;font-weight:700;white-space:nowrap;}
.b-green{background:#DCFCE7;color:#15803D;}
.b-amber{background:#FEF3C7;color:#B45309;}
.b-red{background:#FEF2F2;color:#B91C1C;}
.b-blue{background:#DBEAFE;color:#1D4ED8;}
.b-gray{background:#F1F5F9;color:#475569;}
.pdf-tag{display:inline-block;background:#FEF2F2;color:#B91C1C;font-size:10px;font-weight:800;border-radius:4px;
padding:1px 6px;margin-right:6px;}

/* 카드 / 컨테이너 */
div[data-testid="stVerticalBlockBorderWrapper"]{background:var(--card);border:1px solid var(--line) !important;
border-radius:14px;box-shadow:0 1px 2px rgba(15,23,42,.04);}
div[data-testid="stForm"]{border:0 !important;padding:0 !important;background:transparent !important;}
.card-title{font-size:16px;font-weight:800;color:var(--ink);margin:2px 0 2px 0;}
.card-sub{font-size:12.5px;color:var(--mute);margin-bottom:10px;}

/* KPI */
.kpis{display:grid;gap:12px;margin:4px 0 14px 0;}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;}
.kpi .l{font-size:12px;color:var(--mute);font-weight:600;}
.kpi .v{font-size:24px;font-weight:800;color:var(--ink);margin-top:4px;word-break:break-all;}
.kpi .s{font-size:11.5px;color:var(--mute);margin-top:2px;}
.kpis.mini .kpi{padding:10px 12px;}
.kpis.mini .kpi .v{font-size:18px;}

/* 표 */
.tbl{width:100%;border-collapse:collapse;font-size:13px;background:var(--card);border:1px solid var(--line);
border-radius:12px;overflow:hidden;}
.tbl th{background:#F8FAFC;color:var(--mute);text-align:left;padding:10px 12px;font-weight:700;font-size:12px;
border-bottom:1px solid var(--line);}
.tbl td{padding:10px 12px;border-bottom:1px solid #F1F5F9;color:var(--ink);vertical-align:middle;}
.tbl tr:last-child td{border-bottom:0;}
.tbl .num{text-align:right;font-variant-numeric:tabular-nums;}

/* 배너 */
.banner{border-radius:12px;padding:12px 16px;margin:8px 0 12px 0;font-size:14px;border:1px solid;}
.banner.warn{background:#FEF3C7;border-color:#F59E0B;color:#92400E;}
.banner.err{background:#FEF2F2;border-color:#FCA5A5;color:#991B1B;}
.banner.info{background:#EFF6FF;border-color:#BFDBFE;color:#1E40AF;}
.banner.ok{background:#DCFCE7;border-color:#86EFAC;color:#166534;}

/* 진행 모니터 */
.steps{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 12px 0;}
.step{border-radius:999px;padding:5px 12px;font-size:12.5px;font-weight:700;border:1px solid var(--line);
background:#F8FAFC;color:var(--mute);}
.step i{font-style:normal;font-weight:500;opacity:.8;margin-left:4px;font-size:11px;}
.step.done{background:#DCFCE7;color:#15803D;border-color:#BBF7D0;}
.step.now{background:#DBEAFE;color:#1D4ED8;border-color:#93C5FD;}
.step.fail{background:#FEF2F2;color:#B91C1C;border-color:#FCA5A5;}
.pbar{height:12px;background:#E2E8F0;border-radius:999px;overflow:hidden;margin:6px 0 4px 0;}
.pbar > span{display:block;height:100%;background:linear-gradient(90deg,#2563EB,#60A5FA);border-radius:999px;}
.pbar.done > span{background:#16A34A;}
.pbar.fail > span{background:#DC2626;}
.pct{font-size:12.5px;color:var(--mute);}

/* 답변 카드 */
.ans{background:var(--card);border:1px solid var(--line);border-left:6px solid var(--blue);border-radius:12px;
padding:16px 20px;margin:8px 0 14px 0;font-size:15px;line-height:1.7;}
.ans.blocked{border-left-color:var(--amber);}
.ans .tag{font-size:12px;font-weight:800;margin-bottom:6px;color:var(--blue);}
.ans.blocked .tag{color:var(--amber);}

/* 로그인 */
.hero{background:linear-gradient(160deg,#1B365D 0%,#132744 100%);border-radius:18px;padding:34px 34px;color:#E2E8F0;
min-height:430px;}
.hero .brand{font-size:13px;font-weight:800;letter-spacing:1.5px;color:#93B4E3;}
.hero h1{color:#fff;font-size:34px;margin:6px 0 10px 0;font-weight:800;line-height:1.25;}
.hero p{color:#C7D6EE;font-size:14.5px;line-height:1.7;margin:0 0 20px 0;}
.hero .row{display:flex;justify-content:space-between;gap:14px;background:rgba(255,255,255,.07);
border:1px solid rgba(255,255,255,.12);border-radius:10px;padding:10px 14px;margin-bottom:8px;font-size:13px;}
.hero .row span{color:#9FB6DA;white-space:nowrap;}
.hero .row b{color:#fff;text-align:right;font-weight:700;}
.login-hint{font-size:12px;color:var(--mute);margin-top:8px;}
.svc{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;}
.svc .n{font-size:13px;color:var(--mute);font-weight:700;}
.svc .st{display:flex;align-items:center;gap:8px;margin-top:6px;font-size:18px;font-weight:800;}

/* 버튼 */
button[kind="primary"],button[data-testid="stBaseButton-primary"],
.stFormSubmitButton button[kind="primaryFormSubmit"]{background:var(--blue) !important;border:none !important;
color:#fff !important;border-radius:10px;font-weight:700;}
button[kind="primary"]:hover,button[data-testid="stBaseButton-primary"]:hover{background:var(--blue-h) !important;}
.stButton button,.stDownloadButton button,.stLinkButton a{border-radius:10px;}
div[data-testid="stExpander"]{background:var(--card);border:1px solid var(--line);border-radius:12px;}
.stTextInput input,.stNumberInput input,.stTextArea textarea{border-radius:10px;}
</style>
"""

CSS_HIDE_SIDEBAR = """
<style>
section[data-testid="stSidebar"],div[data-testid="stSidebarCollapsedControl"],
div[data-testid="collapsedControl"]{display:none !important;}
.block-container{max-width:1100px;padding-top:2.5rem;}
</style>
"""


def render_html(markup: str) -> None:
    """선행 공백·빈 줄을 제거해 Markdown이 코드 블록으로 오인하지 않게 한다."""
    cleaned = "\n".join(ln.strip() for ln in markup.splitlines() if ln.strip())
    st.markdown(cleaned, unsafe_allow_html=True)


def S(fn, *args, **kwargs):
    """너비 100% 옵션을 Streamlit 버전에 상관없이 적용한다."""
    try:
        return fn(*args, width="stretch", **kwargs)
    except (TypeError, st.errors.StreamlitAPIException):
        return fn(*args, use_container_width=True, **kwargs)


esc = html.escape


def badge(text: str, kind: str = "gray") -> str:
    return f'<span class="badge b-{kind}">{esc(str(text))}</span>'


def banner(kind: str, text: str) -> None:
    render_html(f'<div class="banner {kind}">{esc(text)}</div>')


def card_title(title: str, sub: str = "") -> None:
    render_html(
        f'<div class="card-title">{esc(title)}</div>' + (f'<div class="card-sub">{esc(sub)}</div>' if sub else "")
    )


def kpi_grid(items: list[tuple], mini: bool = False) -> None:
    cells = "".join(
        f'<div class="kpi"><div class="l">{esc(str(l))}</div><div class="v">{esc(str(v))}</div>'
        + (f'<div class="s">{esc(str(s))}</div>' if s else "")
        + "</div>"
        for l, v, s in [(*it, "")[:3] for it in items]
    )
    render_html(
        f'<div class="kpis{" mini" if mini else ""}" style="grid-template-columns:repeat({len(items)},1fr)">{cells}</div>'
    )


def fmt_dt(v: Any) -> str:
    return str(v)[:16].replace("T", " ") if v else "-"


def fmt_elapsed(sec: Any) -> str:
    try:
        s = float(sec or 0)
    except (TypeError, ValueError):
        return "-"
    return f"{int(s // 60)}분 {int(s % 60)}초" if s >= 60 else f"{s:.0f}초"


def short_model(name: Optional[str]) -> str:
    return (name or "-").split("/")[-1]


# ============================================================
# 세션 / API 유틸
# ============================================================
for _k, _v in {
    "access_token": None,
    "user": None,
    "last_rag_resp": None,
    "cmp_resp": None,
    "monitor_job_id": None,
    "auth_expired": False,
    "up_key": 0,
}.items():
    st.session_state.setdefault(_k, _v)


def get_headers() -> dict:
    token = st.session_state.get("access_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def expire_session() -> None:
    for k in ("access_token", "user", "last_rag_resp", "cmp_resp", "monitor_job_id"):
        st.session_state[k] = None
    st.session_state["auth_expired"] = True
    st.rerun()


def http(method: str, path: str, **kw) -> requests.Response:
    kw.setdefault("timeout", 15)
    r = requests.request(method, f"{API_BASE_URL}{path}", headers=get_headers(), **kw)
    if r.status_code == 401 and st.session_state.get("access_token"):
        expire_session()  # MSG-AUTH-002
    return r


def detail_of(r: requests.Response) -> str:
    try:
        d = r.json().get("detail")
        if isinstance(d, dict):
            return str(d.get("message") or d)
        return str(d) if d else r.text[:200]
    except Exception:
        return r.text[:200]


def route_missing(r: requests.Response) -> bool:
    """엔드포인트 자체가 백엔드에 미등록(404 'Not Found' / 405)인지 판별."""
    if r.status_code == 405:
        return True
    if r.status_code == 404:
        try:
            return str(r.json().get("detail", "")).strip().lower() == "not found"
        except Exception:
            return True
    return False


def fetch_health(force: bool = False) -> tuple[bool, dict]:
    """GET /health (timeout=15). 20초 캐시, force=True면 즉시 재점검."""
    cache = st.session_state.get("_health")
    now = time.time()
    if not force and cache and now - cache["ts"] < HEALTH_TTL:
        return cache["ok"], cache["data"]
    try:
        r = requests.get(HEALTH_URL, timeout=T_HEALTH)
        ok, data = r.status_code == 200, r.json()
    except Exception as e:
        ok, data = False, {"error": str(e)}
    st.session_state["_health"] = {"ts": now, "ok": ok, "data": data}
    return ok, data


def services_of(ok: bool, data: dict) -> dict[str, bool]:
    svc = (data or {}).get("services", {}) if ok else {}
    return {k: svc.get(k) == "ok" for k in ("fastapi", "ollama", "postgres")}


def load_documents() -> list[dict]:
    try:
        r = http("GET", "/documents")
        r.raise_for_status()
        return r.json().get("documents", [])
    except Exception:
        banner("err", MSG_SYS_001)
        return []


def fetch_results(document_id: int) -> list[dict]:
    r = http("GET", f"/documents/{document_id}/results")
    r.raise_for_status()
    return r.json().get("results", [])


def fetch_chunks(result_id: int, element_type: Optional[str] = None, ocr_warn: bool = False) -> list[dict]:
    params: dict = {}
    if element_type and element_type != "전체":
        params["element_type"] = element_type
    if ocr_warn:
        params["ocr_warning_only"] = "true"
    r = http("GET", f"/results/{result_id}/chunks", params=params, timeout=20)
    r.raise_for_status()
    return r.json().get("chunks", [])


def fetch_jobs() -> list[dict]:
    r = http("GET", "/jobs")
    r.raise_for_status()
    return r.json().get("jobs", [])


def fetch_job(job_id: int) -> Optional[dict]:
    r = http("GET", f"/jobs/{job_id}")
    return r.json() if r.status_code == 200 else None


def fetch_queries(limit: int = 20) -> list[dict]:
    r = http("GET", "/rag/queries", params={"limit": limit})
    r.raise_for_status()
    return r.json().get("queries", [])


def ask_rag(question: str, result_id: Optional[int], top_n: int, fetch_k: int, llm_model: str):
    """POST /rag/ask (timeout=240). 반환: (응답 dict | None, 오류 메시지 | None)"""
    try:
        r = http(
            "POST",
            "/rag/ask",
            json={
                "question": question.strip(),
                "result_id": result_id,
                "top_k": top_n,
                "fetch_k": fetch_k,
                "asked_by": (st.session_state.get("user") or {}).get("user_id", 1),
                "llm_model": llm_model,
            },
            timeout=T_ASK,
        )
    except requests.exceptions.Timeout:
        return None, f"응답 대기 시간({T_ASK}초)을 초과했습니다. 노트북 2 GPU 상태를 확인해 주세요."
    except requests.exceptions.ConnectionError:
        return None, MSG_SYS_001
    except Exception as e:
        return None, f"RAG 호출 오류: {e}"
    if r.status_code == 200:
        return r.json(), None
    if r.status_code == 503:
        return None, MSG_RAG_002
    if r.status_code == 400:
        return None, MSG_RAG_001
    return None, f"요청 실패 ({r.status_code}): {detail_of(r)}"


# ---------------- 로컬 파일(방식 A) ----------------
def inside_upload_dir(p: Path) -> bool:
    try:
        return UPLOAD_DIR.resolve() in p.resolve().parents
    except OSError:
        return False


def local_pdf(doc: dict) -> Optional[Path]:
    fp = doc.get("file_path")
    if not fp:
        return None
    p = Path(fp)
    try:
        return p if p.is_file() and inside_upload_dir(p) else None
    except OSError:
        return None


def remove_local(path_str: Optional[str]) -> bool:
    if not path_str:
        return False
    p = Path(path_str)
    try:
        if p.is_file() and inside_upload_dir(p):
            p.unlink()
            return True
    except OSError:
        pass
    return False


# ---------------- 화면 간 이동 / 알림 ----------------
def flash(kind: str, msg: str) -> None:
    st.session_state["_flash"] = (kind, msg)


def show_flash() -> None:
    f = st.session_state.pop("_flash", None)
    if f:
        banner({"success": "ok", "warning": "warn", "error": "err"}.get(f[0], "info"), f[1])
        st.toast(f[1])


def goto(menu: str, **pref) -> None:
    st.session_state["_nav_to"] = menu
    for k, v in pref.items():
        st.session_state[f"_pref_{k}"] = v
    st.rerun()


def safe_select(label: str, options: list, key: str, pref: Optional[str] = None, **kw):
    """다른 화면에서 넘어온 선호값(_pref_*)을 적용하고, 목록에 없는 값은 폐기한다."""
    if pref and f"_pref_{pref}" in st.session_state:
        val = st.session_state.pop(f"_pref_{pref}")
        if val in options:
            st.session_state[key] = val
    if key in st.session_state and st.session_state[key] not in options:
        del st.session_state[key]
    return st.selectbox(label, options, key=key, **kw)


# ---------------- 표시 유틸 ----------------
TABLE_RE = re.compile(r"\|\s*:?-{3,}:?\s*\|")


def render_chunk_body(ch: dict) -> None:
    content = ch.get("content") or ""
    if str(ch.get("element_type", "")).upper() == "TABLE" or TABLE_RE.search(content):
        st.markdown(content)
    else:
        st.text(content)


def warn_pages_of(meta: dict) -> list[int]:
    raw = meta.get("ocr_warning_pages")
    items = list(raw.keys()) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    pages: list[int] = []
    for it in items:
        v = it.get("page_no", it.get("page")) if isinstance(it, dict) else it
        try:
            pages.append(int(v))
        except (TypeError, ValueError):
            continue
    return sorted(set(pages))


def ocr_banner(meta: dict) -> None:
    pages = warn_pages_of(meta)
    if pages:
        banner("warn", MSG_RSLT_003.format(n=len(pages), pages=", ".join(map(str, pages))))


def result_label(r: dict) -> str:
    return (
        f"v{r['result_version']} · {r.get('parser_type', '')} · {short_model(r.get('embedding_model'))} · "
        f"{r.get('chunk_count', 0)}청크 (result_id={r['result_id']})"
    )


def filter_page_expr(df: pd.DataFrame, expr: str) -> pd.DataFrame:
    """'12' 또는 '10-15' 형태의 페이지 필터."""
    expr = (expr or "").strip().lower().replace("p.", "")
    if not expr or df.empty:
        return df
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", expr)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return df[(df["page_no"] >= lo) & (df["page_no"] <= hi)]
    if expr.isdigit():
        return df[df["page_no"] == int(expr)]
    return df


def answer_card(resp: dict) -> None:
    grounded = bool(resp.get("is_grounded"))
    text = (resp.get("answer") or "").strip() or (MSG_RAG_003 if not grounded else "")
    tag = "근거 기반 답변" if grounded else f"답변 차단 · {resp.get('blocked_stage') or '근거 부족'}"
    render_html(
        f'<div class="ans{"" if grounded else " blocked"}"><div class="tag">{esc(tag)}</div>'
        f'{esc(text).replace(chr(10), "<br>")}</div>'
    )


def rag_kpis(resp: dict, mini: bool = False) -> None:
    th = resp.get("thresholds") or {}
    t1, t2 = th.get("stage1_vec", DEF_T1), th.get("stage2_rerank", DEF_T2)
    rr = resp.get("max_rerank_score")
    kpi_grid(
        [
            ("근거 기반 여부", "PASS" if resp.get("is_grounded") else "차단", resp.get("blocked_stage") or ""),
            ("1차 최고 유사도", f"{(resp.get('max_similarity') or 0):.4f}", f"기준 {t1}"),
            ("2차 리랭커 점수", f"{rr:.4f}" if rr is not None else "-", f"기준 {t2}"),
            ("응답 시간", f"{(resp.get('latency_ms') or 0) / 1000:.2f}초", ""),
        ],
        mini=mini,
    )


def source_expanders(resp: dict) -> None:
    for i, src in enumerate(resp.get("sources", []), 1):
        v = src.get("result_version")
        label = (
            f"근거 {i} · {src.get('file_name')} ({'v' + str(v) + ' · ' if v else ''}p.{src.get('page_no')}) "
            f"· 1차 {src.get('vec_score')} · 2차 {src.get('rerank_score')}"
        )
        with st.expander(label, expanded=(i == 1)):
            render_chunk_body(src)


# ============================================================
# 공통: 스타일 주입
# ============================================================
st.markdown(CSS, unsafe_allow_html=True)


# ============================================================
# SCR-01 로그인 및 서버 연결 상태 점검
# ============================================================
def render_login() -> None:
    st.markdown(CSS_HIDE_SIDEBAR, unsafe_allow_html=True)
    ok, data = fetch_health()
    spec = data if ok else {}
    th = spec.get("thresholds") or {}
    emb = short_model(spec.get("embedding_model") or DEF_EMB)
    rer = short_model(spec.get("reranker_model") or DEF_RERANK)
    llm = spec.get("llm_model") or DEF_LLM
    parser = spec.get("parser_type") or "DOCLING"

    left, right = st.columns([1.2, 1], gap="large")
    with left:
        render_html(
            f"""
            <div class="hero">
            <div class="brand">AI RAG</div>
            <h1>문서 분석 시스템</h1>
            <p>PDF 문서를 전처리·청킹·임베딩하여 근거 기반(RAG) 질의응답과 버전별 품질 비교를 제공하는 폐쇄망 PoC 서비스입니다.</p>
            <div class="row"><span>활성 파서</span><b>{esc(parser)}</b></div>
            <div class="row"><span>임베딩 · 리랭커</span><b>{esc(emb)} ({th.get('stage1_vec', DEF_T1)}) → {esc(rer)} ({th.get('stage2_rerank', DEF_T2)})</b></div>
            <div class="row"><span>답변 LLM</span><b>{esc(llm)} · num_ctx=4096 · temperature=0.0</b></div>
            <div class="row"><span>파일 저장</span><b>방식 A — 원본은 노트북 3 로컬, 분석 시에만 전송</b></div>
            </div>
            """
        )
    with right:
        with st.container(border=True):
            card_title("로그인", "사전 발급된 계정으로 로그인해 주세요.")
            if st.session_state.get("auth_expired"):
                banner("warn", MSG_AUTH_002)
            with st.form("login_form"):
                login_id = st.text_input("아이디", placeholder="예: admin1", key="login_id")
                password = st.text_input("비밀번호", type="password", key="password")
                submitted = S(st.form_submit_button, "로그인", type="primary")
            render_html('<div class="login-hint">회원가입 없음 · 계정 문의는 관리자(admin1)에게 해 주세요.</div>')

            if submitted:
                if not login_id.strip() or not password:
                    st.warning("아이디와 비밀번호를 모두 입력해 주세요.")
                else:
                    try:
                        r = requests.post(
                            f"{API_BASE_URL}/auth/login",
                            json={"login_id": login_id.strip(), "password": password},
                            timeout=T_LOGIN,
                        )
                        if r.status_code == 200:
                            p = r.json()
                            st.session_state.update(access_token=p["access_token"], user=p["user"], auth_expired=False)
                            st.session_state["menu"] = M_DOCS
                            st.rerun()
                        elif r.status_code == 401:
                            st.error(MSG_AUTH_001)
                        elif r.status_code == 400:
                            st.warning(detail_of(r))
                        else:
                            st.error(f"로그인 실패 ({r.status_code}): {detail_of(r)}")
                    except requests.exceptions.RequestException:
                        st.error(MSG_SYS_001)

    # 하단: 서버 연결 상태 패널
    st.write("")
    card_title("서버 연결 상태", "노트북 2(FastAPI · Ollama) / 노트북 3(PostgreSQL + pgvector)")
    if not ok:
        banner("err", MSG_SYS_001)
    state = services_of(ok, data)
    cols = st.columns(3)
    for col, (key, name) in zip(cols, [("fastapi", "FastAPI"), ("ollama", "Ollama"), ("postgres", "PostgreSQL + pgvector")]):
        good = state[key]
        with col:
            render_html(
                f'<div class="svc"><div class="n">{name}</div><div class="st">'
                f'<span class="dot {"ok" if good else "err"}"></span>{"정상" if good else "장애"}</div></div>'
            )
    if S(st.button, "↻ 상태 새로고침"):
        fetch_health(force=True)
        st.rerun()


if not st.session_state["access_token"]:
    render_login()
    st.stop()


# ============================================================
# SCR-00 공통 레이아웃: 사이드바 + Topbar
# ============================================================
user = st.session_state["user"] or {}
h_ok, h_data = fetch_health()
svc_state = services_of(h_ok, h_data)
all_ok = h_ok and h_data.get("status") == "ok" and all(svc_state.values())

if "_nav_to" in st.session_state:
    st.session_state["menu"] = st.session_state.pop("_nav_to")
st.session_state.setdefault("menu", M_DOCS)

with st.sidebar:
    render_html('<div class="sb-brand"><div class="t1">AI RAG</div><div class="t2">문서 분석 시스템</div></div>')
    render_html(
        f'<div class="sb-parser"><span>활성 파서</span><b>{esc((h_data or {}).get("parser_type") or "DOCLING")}</b></div>'
    )
    render_html('<div class="sb-label">업무 메뉴</div>')
    menu = st.radio("업무 메뉴", MENUS, key="menu", label_visibility="collapsed")

    render_html('<div class="sb-label">서버 상태</div>')
    dots = "".join(
        f'<div class="sb-dot"><span class="dot {"ok" if svc_state[k] else "err"}"></span>{n}</div>'
        for k, n in [("fastapi", "FastAPI"), ("ollama", "Ollama"), ("postgres", "DB pgvector")]
    )
    render_html(f'<div class="sb-dots">{dots}</div>')
    if S(st.button, "↻ 상태 다시 확인", key="sb_health"):
        fetch_health(force=True)
        st.rerun()

    render_html(
        f'<div class="sb-label">로그인 사용자</div><div class="sb-user"><div class="n">{esc(user.get("user_name", "사용자"))}</div>'
        f'<div class="r">{esc(user.get("role", "USER"))}</div></div>'
    )
    if S(st.button, "로그아웃", key="sb_logout"):
        try:
            requests.post(f"{API_BASE_URL}/auth/logout", headers=get_headers(), timeout=5)
        except Exception:
            pass
        for k in ("access_token", "user", "last_rag_resp", "cmp_resp", "monitor_job_id"):
            st.session_state[k] = None
        st.session_state["auth_expired"] = False
        st.rerun()

render_html(
    f'<div class="topbar"><div class="crumb">AI RAG / <b>{esc(menu.split(". ", 1)[-1])}</b></div>'
    f'<div>{badge("시스템 정상", "green") if all_ok else badge("일부 서버 점검 필요", "amber")}</div></div>'
)
show_flash()

POLL_AGAIN = False  # SCR-03 모니터가 true로 바꾸면 스크립트 끝에서 2초 후 재실행


# ============================================================
# SCR-02 문서 업로드 및 저장소 관리 (+ SCR-02-POP 삭제 확인)
# ============================================================
def rollback_local(p: Optional[Path]) -> None:
    try:
        if p and p.exists():
            p.unlink()
    except OSError:
        pass


def handle_upload(up) -> None:
    data = up.getvalue()
    if not up.name.lower().endswith(".pdf") or not data or len(data) > MAX_FILE_BYTES or not data.startswith(b"%PDF"):
        st.error(MSG_DOC_001)
        return
    local: Optional[Path] = None
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        local = UPLOAD_DIR / f"{uuid.uuid4()}.pdf"
        local.write_bytes(data)
    except OSError as e:
        st.error(f"노트북 3 로컬 저장에 실패했습니다: {e}")
        return
    try:
        r = http(
            "POST",
            "/documents",
            files={"file": (up.name, data, "application/pdf")},
            data={"uploaded_by": user.get("user_id", 1), "storage_path": str(local)},
            timeout=60,
        )
    except requests.exceptions.RequestException:
        rollback_local(local)
        st.error(MSG_SYS_001)
        return
    if r.status_code == 201:
        pages = (r.json().get("document") or {}).get("page_count", "-")
        st.session_state["up_key"] += 1
        flash("success", MSG_DOC_003.format(page_count=pages))
        st.rerun()
    rollback_local(local)  # 409 · 오류 시 방금 저장한 로컬 파일 즉시 삭제
    if r.status_code == 409:
        st.warning(MSG_DOC_002)
    elif r.status_code == 400:
        st.error(MSG_DOC_001)
    else:
        st.error(f"등록 실패 ({r.status_code}): {detail_of(r)}")


def delete_document(doc: dict) -> tuple[str, str]:
    try:
        r = http("DELETE", f"/documents/{doc['document_id']}")
    except requests.exceptions.RequestException:
        return "error", MSG_SYS_001
    if r.status_code in (200, 204):
        deleted = None
        try:
            deleted = r.json().get("deleted_file_path")
        except Exception:
            pass
        removed = remove_local(deleted) or remove_local(doc.get("file_path"))
        return "ok", "문서를 삭제했습니다." + (" (노트북 3 로컬 PDF 포함)" if removed else "")
    if r.status_code == 403:
        return "error", "다른 사용자가 등록한 문서는 삭제할 수 없습니다. (403)"
    if r.status_code == 409:
        return "warn", MSG_DOC_004
    if route_missing(r):
        return "warn", "삭제 API(DELETE /api/v1/documents/{id})가 백엔드에 아직 등록되지 않았습니다. 백엔드 반영 후 사용할 수 있습니다."
    return "error", f"삭제 실패 ({r.status_code}): {detail_of(r)}"


def delete_body(doc: dict, inline: bool = False) -> None:
    st.markdown(f"**{doc['file_name']}** 문서를 삭제할까요?")
    st.caption("분석 결과·청크가 함께 삭제되며, 노트북 3 로컬 PDF도 삭제됩니다. 되돌릴 수 없습니다.")
    c1, c2 = st.columns(2)
    if S(c1.button, "삭제 확인", type="primary", key=f"del_ok_{doc['document_id']}"):
        kind, msg = delete_document(doc)
        if kind == "ok":
            st.session_state.pop("del_confirm", None)
            flash("success", msg)
            st.rerun()
        banner({"warn": "warn", "error": "err"}[kind], msg)
    if S(c2.button, "취소", key=f"del_cancel_{doc['document_id']}"):
        st.session_state.pop("del_confirm", None)
        st.rerun()


if hasattr(st, "dialog"):

    @st.dialog("문서 삭제 확인")
    def delete_dialog(doc: dict) -> None:
        delete_body(doc)


def render_docs_screen() -> None:
    docs = load_documents()

    with st.container(border=True):
        card_title("PDF 업로드", "50MB 이하 · .pdf · %PDF 헤더 검증 · 노트북 3(UPLOAD_DIR)에 직접 저장 후 메타를 등록합니다.")
        up = st.file_uploader("PDF 파일을 끌어다 놓거나 선택하세요", type=["pdf"], key=f"uploader_{st.session_state['up_key']}")
        if S(st.button, "업로드", type="primary", disabled=up is None, key="btn_upload") and up is not None:
            handle_upload(up)

    total = len(docs)
    used_mb = sum((d.get("file_size_bytes") or 0) for d in docs) / (1024 * 1024)
    done = sum(1 for d in docs if d.get("doc_status") == "ANALYZED")
    kpi_grid(
        [
            ("총 저장 파일 수", f"{total}건", ""),
            ("노트북 3 사용 용량", f"{used_mb:,.1f} MB", "등록된 PDF 용량 합계"),
            ("분석 완료 문서", f"{done} / {total}", "건 / 전체"),
        ]
    )

    with st.container(border=True):
        card_title("저장 파일 목록")
        f1, f2 = st.columns([2, 1])
        kw = f1.text_input("키워드 (파일명·업로더)", key="doc_kw", placeholder="검색어 입력")
        stat = f2.selectbox("상태", ["ALL", "ANALYZED", "UPLOADED"], key="doc_stat")
        view = [
            d
            for d in docs
            if (stat == "ALL" or d.get("doc_status") == stat)
            and (not kw.strip() or kw.strip().lower() in f"{d.get('file_name', '')} {d.get('uploader_name', '')}".lower())
        ]
        if not view:
            st.info("조건에 맞는 문서가 없습니다.")
        else:
            rows = "".join(
                f'<tr><td class="num">{d["document_id"]}</td>'
                f'<td><span class="pdf-tag">PDF</span>{esc(str(d.get("file_name")))}</td>'
                f'<td>{esc(str(d.get("uploader_name") or "-"))}</td>'
                f'<td class="num">{d.get("page_count") or "-"}</td>'
                f'<td class="num">{(d.get("file_size_bytes") or 0) / (1024 * 1024):.2f} MB</td>'
                f'<td>{badge(d.get("doc_status", "-"), "green" if d.get("doc_status") == "ANALYZED" else "gray")}</td>'
                f'<td>{"v" + str(d["latest_result_version"]) if d.get("latest_result_version") else "-"}</td>'
                f'<td>{fmt_dt(d.get("uploaded_at"))}</td></tr>'
                for d in view
            )
            render_html(
                '<table class="tbl"><thead><tr><th>ID</th><th>파일명</th><th>업로더</th><th>쪽수</th><th>용량</th>'
                f"<th>상태</th><th>최신 버전</th><th>등록일시</th></tr></thead><tbody>{rows}</tbody></table>"
            )

            st.write("")
            ids = [d["document_id"] for d in view]
            by_id = {d["document_id"]: d for d in view}
            sel = safe_select(
                "작업 대상 문서",
                ids,
                key="scr2_sel",
                format_func=lambda i: f"[{i}] {by_id[i]['file_name']}",
            )
            doc = by_id[sel]
            b1, b2, b3 = st.columns(3)
            lp = local_pdf(doc)
            if lp:
                S(b1.download_button, "↓ 원본 PDF", data=lp.read_bytes(), file_name=doc["file_name"], mime="application/pdf", key="dl_pdf")
            else:
                S(b1.button, "↓ 원본 PDF", disabled=True, key="dl_pdf_off", help="노트북 3 로컬(UPLOAD_DIR)에 원본이 없습니다.")
            if doc.get("latest_result_id"):
                if S(b2.button, "결과 보기 →", type="primary", key="go_result"):
                    goto(M_RESULT, doc=doc["document_id"], res=doc["latest_result_id"])
            else:
                if S(b2.button, "분석 요청 →", type="primary", key="go_job"):
                    goto(M_JOB, doc=doc["document_id"])
            if S(b3.button, "삭제", key="btn_delete"):
                if hasattr(st, "dialog"):
                    delete_dialog(doc)
                else:
                    st.session_state["del_confirm"] = doc["document_id"]
            if not hasattr(st, "dialog") and st.session_state.get("del_confirm") == doc["document_id"]:
                with st.container(border=True):
                    delete_body(doc, inline=True)


# ============================================================
# SCR-03 분석 요청 및 실시간 모니터링 (+ SCR-03-ST)
# ============================================================
def step_state(job: dict, idx: int) -> str:
    status, cur, err = job.get("status"), job.get("current_step"), job.get("error_step")
    order = [s[0] for s in STEPS]
    if status == "COMPLETED":
        return "done"
    if status == "FAILED" and err in order:
        e = order.index(err)
        return "done" if idx < e else ("fail" if idx == e else "")
    if status in ("PROCESSING", "CANCELLED") and cur in order:
        c = order.index(cur)
        return "done" if idx < c else ("now" if idx == c and status == "PROCESSING" else "")
    return ""


def render_monitor(job: dict) -> None:
    status = job.get("status", "-")
    kind = {"COMPLETED": "green", "PROCESSING": "blue", "QUEUED": "amber", "FAILED": "red", "CANCELLED": "gray"}.get(status, "gray")
    pct = max(0, min(100, int(job.get("progress_pct") or 0)))
    render_html(
        f'<div>{badge(status, kind)} &nbsp; <b>{esc(str(job.get("file_name", "")))}</b> '
        f'<span class="pct">· job_id={job.get("job_id")}</span></div>'
    )
    chips = "".join(
        f'<span class="step {step_state(job, i)}">{"✓ " if step_state(job, i) == "done" else ""}{lbl}<i>{rng}</i></span>'
        for i, (_, lbl, rng) in enumerate(STEPS)
    )
    render_html(f'<div class="steps">{chips}</div>')
    cls = "done" if status == "COMPLETED" else ("fail" if status == "FAILED" else "")
    render_html(f'<div class="pbar {cls}"><span style="width:{pct}%"></span></div><div class="pct">{pct}%</div>')

    cur_label = next((lbl for k, lbl, _ in STEPS if k == job.get("current_step")), "-")
    pages = f"{job.get('processed_pages', 0)}/{job.get('total_pages', '-')}쪽"
    gpu = {"PROCESSING": "사용 중", "QUEUED": "대기 중"}.get(status, "유휴")
    kpi_grid(
        [
            ("현재 단계", cur_label, f"처리 페이지 {pages}"),
            ("경과 시간", fmt_elapsed(job.get("elapsed_sec")), ""),
            ("GPU 8GB 상태", gpu, "작업 상태 기준 표시"),
        ],
        mini=True,
    )

    if status == "QUEUED":
        st.info(MSG_JOB_002)
    elif status == "FAILED":
        st.error(MSG_JOB_003.format(error_step=job.get("error_step") or "-", error_message=job.get("error_message") or "-"))
    elif status == "CANCELLED":
        st.warning(MSG_JOB_004)


def render_job_screen() -> None:
    global POLL_AGAIN
    docs = load_documents()
    by_id = {d["document_id"]: d for d in docs}

    with st.container(border=True):
        card_title("분석 설정", "현재 시나리오 파서로 범용 청킹 옵션을 설정해 분석을 요청합니다.")
        if not docs:
            st.info("등록된 문서가 없습니다. [1. 문서 저장소]에서 PDF를 먼저 업로드해 주세요.")
        else:
            ids = list(by_id)
            sel = safe_select("대상 문서", ids, key="scr3_doc", pref="doc", format_func=lambda i: f"[{i}] {by_id[i]['file_name']}")
            doc = by_id[sel]
            render_html(
                f'<div class="card-sub">활성 파서 {badge((h_data or {}).get("parser_type") or "DOCLING", "blue")} (읽기전용, .env 고정)</div>'
            )
            c1, c2, c3 = st.columns(3)
            strategy = c1.selectbox("청킹 전략", ["AUTO", "BY_TITLE", "FIXED_SIZE"], key="scr3_strategy")
            size = c2.number_input("청크 크기", min_value=100, max_value=8000, value=1000, step=100, key="scr3_size")
            overlap = c3.number_input("오버랩", min_value=0, max_value=4000, value=150, step=50, key="scr3_overlap")
            bad_overlap = overlap >= size
            if bad_overlap:
                st.error("오버랩은 청크 크기보다 작아야 합니다. (400)")

            lp = local_pdf(doc)
            manual = None
            if lp:
                st.caption("노트북 3 로컬 원본을 자동 첨부(multipart)하여 노트북 2로 전송합니다.")
            else:
                st.warning("노트북 3 로컬에 원본 PDF가 없습니다. 분석용 PDF를 직접 첨부해 주세요.")
                manual = st.file_uploader("분석용 PDF 첨부", type=["pdf"], key="job_pdf")

            blocked = bad_overlap or (lp is None and manual is None)
            if S(st.button, "분석 요청", type="primary", disabled=blocked, key="btn_job"):
                files = (
                    {"file": (doc["file_name"], lp.read_bytes(), "application/pdf")}
                    if lp
                    else {"file": (manual.name, manual.getvalue(), "application/pdf")}
                )
                try:
                    r = http(
                        "POST",
                        "/jobs",
                        data={
                            "document_id": doc["document_id"],
                            "chunk_strategy": strategy,
                            "chunk_size": int(size),
                            "chunk_overlap": int(overlap),
                            "requested_by": user.get("user_id", 1),
                        },
                        files=files,
                        timeout=60,
                    )
                    if r.status_code == 202:
                        st.session_state["monitor_job_id"] = r.json()["job"]["job_id"]
                        flash("success", f"분석 작업이 접수되었습니다. (job_id={st.session_state['monitor_job_id']})")
                        st.rerun()
                    elif r.status_code == 409:
                        st.warning(MSG_JOB_001)
                        m = re.search(r"job_id=(\d+)", detail_of(r))
                        if m:
                            st.session_state["monitor_job_id"] = int(m.group(1))
                    elif r.status_code in (502, 503):
                        st.error(MSG_SYS_001)
                    else:
                        st.error(f"요청 실패 ({r.status_code}): {detail_of(r)}")
                except requests.exceptions.RequestException:
                    st.error(MSG_SYS_001)

    # ---- 실시간 진행 모니터 ----
    try:
        jobs = fetch_jobs()
    except Exception:
        jobs = []
        banner("err", MSG_SYS_001)

    job_id = st.session_state.get("monitor_job_id")
    if job_id is None:  # 새로고침 자동 복구: 진행 중인 가장 최근 작업을 다시 붙잡는다
        active = [j for j in jobs if j.get("status") in ACTIVE_STATUS]
        if active:
            job_id = max(j["job_id"] for j in active)
            st.session_state["monitor_job_id"] = job_id

    with st.container(border=True):
        card_title("실시간 진행 모니터")
        job = fetch_job(job_id) if job_id else None
        if not job:
            st.info("모니터링 중인 분석 작업이 없습니다.")
        else:
            render_monitor(job)
            active_now = job.get("status") in ACTIVE_STATUS
            b1, b2, b3 = st.columns([1.2, 1, 1])
            poll = b1.checkbox("2초 자동 폴링", value=True, key="poll")
            if S(b2.button, "↻ 새로고침", key="btn_refresh_job"):
                st.rerun()
            if active_now and S(b3.button, "■ 분석 중단", key="btn_cancel"):
                try:
                    r = http("POST", f"/jobs/{job['job_id']}/cancel")
                    if r.status_code == 200:
                        flash("warning", MSG_JOB_004)
                        st.rerun()
                    elif route_missing(r):
                        st.warning("중단 API(POST /api/v1/jobs/{id}/cancel)가 백엔드에 아직 등록되지 않았습니다.")
                    elif r.status_code == 409:
                        st.info("이미 완료·실패·중단된 작업입니다.")
                    else:
                        st.error(f"중단 실패 ({r.status_code}): {detail_of(r)}")
                except requests.exceptions.RequestException:
                    st.error(MSG_SYS_001)
            if job.get("status") == "COMPLETED":
                if S(st.button, "결과 보기 →", type="primary", key="btn_job_result"):
                    rid = None
                    try:
                        res = fetch_results(job["document_id"])
                        rid = next((r["result_id"] for r in res if r.get("job_id") == job["job_id"]), None)
                        rid = rid or (res[0]["result_id"] if res else None)
                    except Exception:
                        pass
                    goto(M_RESULT, doc=job["document_id"], res=rid)
            if poll and active_now:
                POLL_AGAIN = True

    # ---- 작업 이력 ----
    with st.container(border=True):
        card_title("최근 작업 이력")
        if S(st.button, "↻ 이력 새로고침", key="btn_hist"):
            st.rerun()
        if jobs:
            df = pd.DataFrame(jobs)
            cols = [c for c in ["job_id", "document_id", "file_name", "status", "current_step", "progress_pct", "requested_at"] if c in df]
            S(st.dataframe, df[cols], hide_index=True)
        else:
            st.info("작업 이력이 없습니다.")


# ============================================================
# SCR-04 분석 결과 및 청크 품질 조회
# ============================================================
def render_result_screen() -> None:
    docs = [d for d in load_documents() if d.get("latest_result_id")]
    if not docs:
        st.info(MSG_RSLT_001)
        return
    by_id = {d["document_id"]: d for d in docs}

    with st.container(border=True):
        card_title("문서 · 결과 버전 선택")
        c1, c2 = st.columns(2)
        with c1:
            did = safe_select("문서", list(by_id), key="scr4_doc", pref="doc", format_func=lambda i: f"[{i}] {by_id[i]['file_name']}")
        try:
            results = fetch_results(did)
        except Exception:
            banner("err", MSG_SYS_001)
            return
        if not results:
            st.info(MSG_RSLT_001)
            return
        res_by_id = {r["result_id"]: r for r in results}
        with c2:
            rid = safe_select("결과 버전", list(res_by_id), key="scr4_res", pref="res", format_func=lambda i: result_label(res_by_id[i]))
    meta = res_by_id[rid]

    strat = meta.get("chunk_strategy") or "-"
    kpi_grid(
        [
            ("총 청크 수", f"{meta.get('chunk_count', 0):,}", ""),
            ("OCR 수행 페이지", f"{meta.get('ocr_page_count') or 0}쪽", ""),
            ("OCR 경고 감지", f"{len(warn_pages_of(meta))}건", ""),
            ("임베딩 · 전략", short_model(meta.get("embedding_model")), f"{strat} · {meta.get('chunk_size', '-')}/{meta.get('chunk_overlap', '-')}"),
        ]
    )
    ocr_banner(meta)

    with st.container(border=True):
        card_title("필터 · 내보내기")
        f1, f2, f3, f4, f5 = st.columns([1.1, 1, 1.6, 0.9, 0.9])
        etype = f1.selectbox("유형", ["전체", "TEXT", "TABLE", "OCR"], key="scr4_type")
        warn_only = f2.checkbox("OCR 경고만", key="scr4_warn")
        q = f3.text_input("페이지/키워드", key="scr4_q", placeholder="예: 12 · 10-15 · 측정기기")
        S(f4.link_button, "⬇ CSV", f"{API_BASE_URL}/results/{rid}/export?fmt=csv")
        S(f5.link_button, "⬇ MD", f"{API_BASE_URL}/results/{rid}/export?fmt=md")

    try:
        chunks = fetch_chunks(rid, element_type=etype, ocr_warn=warn_only)
    except Exception:
        banner("err", MSG_SYS_001)
        return
    q = q.strip()
    if q:
        m = re.fullmatch(r"(?:p\.?\s*)?(\d+)(?:\s*-\s*(\d+))?", q.lower())
        if m:
            lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
            chunks = [c for c in chunks if lo <= (c.get("page_no") or 0) <= hi]
        else:
            ql = q.lower()
            chunks = [c for c in chunks if ql in f"{c.get('content', '')} {c.get('section_title', '')}".lower()]

    st.caption(f"조회된 청크 {len(chunks):,}개")
    if not chunks:
        st.info("필터 조건에 일치하는 청크가 없습니다.")
        return
    per = 50
    pages_n = (len(chunks) - 1) // per + 1
    pg = st.number_input("목록 페이지", min_value=1, max_value=pages_n, value=1, step=1, key="scr4_pg") if pages_n > 1 else 1
    for ch in chunks[(pg - 1) * per : pg * per]:
        warn = " · ⚠ OCR 경고" if ch.get("is_ocr_warning") else ""
        title = f"청크 {ch.get('chunk_index')} · p.{ch.get('page_no')} · {ch.get('element_type')}{warn} · {ch.get('section_title') or '-'}"
        with st.expander(title):
            if ch.get("ocr_confidence") is not None:
                st.caption(f"OCR 신뢰도 {ch['ocr_confidence']}")
            render_chunk_body(ch)


# ============================================================
# SCR-05 전체 참고 문서 기반 RAG 질문하기
# ============================================================
def set_example(text: str) -> None:
    st.session_state["rag_q"] = text


def render_rag_screen() -> None:
    docs = load_documents()
    ready = [d for d in docs if d.get("latest_result_id")]

    with st.expander(f"참고 문서 목록 (전처리 완료 {len(ready)}건)", expanded=False):
        if ready:
            rows = "".join(
                f'<tr><td>{esc(str(d["file_name"]))}</td><td>v{d["latest_result_version"]}</td>'
                f'<td class="num">{d.get("latest_chunk_count") or 0:,}</td></tr>'
                for d in ready
            )
            render_html(
                f'<table class="tbl"><thead><tr><th>문서명</th><th>적용 버전</th><th>청크 수</th></tr></thead><tbody>{rows}</tbody></table>'
            )
        else:
            st.info(MSG_RSLT_001)

    with st.container(border=True):
        card_title("질문 입력", "문서를 고르지 않아도 전처리 완료된 전체 참고 문서에서 자동 검색합니다.")
        e1, e2 = st.columns(2)
        S(e1.button, "정상 예시 질문 입력", on_click=set_example, args=(EX_GOOD,), key="ex_good")
        S(e2.button, "함정 예시 질문 입력 (근거 없음)", on_click=set_example, args=(EX_TRAP,), key="ex_trap")
        question = st.text_input("질문", key="rag_q", placeholder=EX_GOOD)
        c1, c2, c3 = st.columns(3)
        top_n = c1.slider("최종 근거 수 (top_n)", 1, 5, 3, key="rag_topn")
        fetch_k = c2.slider("1차 후보 수 (fetch_k)", 5, 20, 10, key="rag_fetchk")
        llm = c3.selectbox("답변 모델", ["qwen3:8b", "qwen3.5:4b"], key="rag_llm")
        if S(st.button, "질문하기", type="primary", disabled=not ready, key="btn_ask"):
            if not question.strip():
                st.warning(MSG_RAG_001)
            else:
                with st.spinner("1차 검색(KURE-v1) → 2차 재채점(bge-reranker) → LLM 답변 생성 중… (최대 1~2분)"):
                    resp, err = ask_rag(question, None, top_n, fetch_k, llm)
                if err:
                    st.error(err)
                else:
                    st.session_state["last_rag_resp"] = resp

    resp = st.session_state.get("last_rag_resp")
    if resp:
        st.write("")
        rag_kpis(resp)
        st.caption(f"검색 범위 {resp.get('searched_doc_count', '-')}건 · 모델 {resp.get('llm_model', '-')}")
        answer_card(resp)
        if resp.get("sources"):
            card_title("근거 청크")
            source_expanders(resp)

    with st.expander("최근 질의 이력 (rag_query_logs)", expanded=False):
        S(st.button, "↻ 이력 새로고침", key="btn_qhist")
        try:
            rows = fetch_queries(20)
            if rows:
                df = pd.DataFrame(rows)
                df["is_grounded"] = df["is_grounded"].map({True: "근거 기반", False: "차단"})
                cols = [c for c in ["query_log_id", "question", "is_grounded", "llm_model", "latency_ms", "created_at"] if c in df]
                S(st.dataframe, df[cols], hide_index=True)
            else:
                st.info("질의 이력이 없습니다.")
        except Exception:
            banner("err", MSG_SYS_001)


# ============================================================
# SCR-06 버전별 결과 2단 비교
# ============================================================
def render_compare_screen() -> None:
    docs = load_documents()
    if not docs:
        st.info(MSG_RSLT_001)
        return
    by_id = {d["document_id"]: d for d in docs}

    with st.container(border=True):
        card_title("비교 대상 선택")
        did = safe_select("문서", list(by_id), key="scr6_doc", format_func=lambda i: f"[{i}] {by_id[i]['file_name']}")
        try:
            results = fetch_results(did)
        except Exception:
            banner("err", MSG_SYS_001)
            return
        if len(results) < 2:
            st.info(MSG_RSLT_002)
            return
        rb = {r["result_id"]: r for r in results}
        ids = list(rb)
        c1, c2 = st.columns(2)
        lid = c1.selectbox("좌측 버전", ids, index=0, key="cmp_l", format_func=lambda i: result_label(rb[i]))
        rid = c2.selectbox("우측 버전", ids, index=1, key="cmp_r", format_func=lambda i: result_label(rb[i]))
        same = lid == rid
        if same:
            banner("warn", "동일한 버전이 선택되었습니다. 서로 다른 두 버전을 선택해 주세요.")
        page_expr = st.text_input("페이지 동기 필터 (좌·우 공통)", key="cmp_page", placeholder="예: 12 또는 10-15")

    left, right = st.columns(2, gap="medium")
    for col, tag, res_id in ((left, "좌측", lid), (right, "우측", rid)):
        meta = rb[res_id]
        with col:
            with st.container(border=True):
                card_title(f"{tag} · v{meta['result_version']}", result_label(meta))
                b1, b2 = st.columns(2)
                S(b1.link_button, "⬇ CSV", f"{API_BASE_URL}/results/{res_id}/export?fmt=csv")
                S(b2.link_button, "⬇ MD", f"{API_BASE_URL}/results/{res_id}/export?fmt=md")
                kpi_grid(
                    [
                        ("청크 수", f"{meta.get('chunk_count', 0):,}", ""),
                        ("OCR 경고", f"{len(warn_pages_of(meta))}건", ""),
                        ("임베딩", short_model(meta.get("embedding_model")), ""),
                    ],
                    mini=True,
                )
                ocr_banner(meta)
                try:
                    df = pd.DataFrame(fetch_chunks(res_id))
                except Exception:
                    df = pd.DataFrame()
                if df.empty:
                    st.info("조회된 청크가 없습니다.")
                else:
                    df = filter_page_expr(df, page_expr)
                    S(st.dataframe, df[["chunk_index", "page_no", "element_type", "content"]], hide_index=True, height=420)

    with st.container(border=True):
        card_title("공통 질문 비교", "GPU 8GB 보호를 위해 좌측 호출이 끝난 뒤 우측을 순차 호출합니다.")
        q = st.text_input("비교 질문", key="cmp_q", placeholder=EX_GOOD, disabled=same)
        llm = st.selectbox("답변 모델", ["qwen3:8b", "qwen3.5:4b"], key="cmp_llm", disabled=same)
        run = S(st.button, "양쪽 비교 질문", type="primary", disabled=same, key="btn_cmp")

        out_l, out_r = st.columns(2, gap="medium")
        slots = {"L": out_l.container(), "R": out_r.container()}

        def show(slot, tag: str, resp: dict) -> None:
            with slot:
                card_title(tag)
                rag_kpis(resp, mini=True)
                answer_card(resp)
                if resp.get("sources"):
                    source_expanders(resp)

        if run:
            if not q.strip():
                st.warning(MSG_RAG_001)
            else:
                store: dict = {"ids": (lid, rid), "L": None, "R": None, "err": {}}
                for side, res_id, tag in (("L", lid, "좌측"), ("R", rid, "우측")):
                    with slots[side]:
                        with st.spinner(f"{tag} 버전 질의 중…"):
                            resp, err = ask_rag(q, res_id, 3, 10, llm)
                    if err:
                        store["err"][side] = err
                        with slots[side]:
                            st.error(err)
                    else:
                        store[side] = resp
                        show(slots[side], f"{tag} 답변", resp)
                st.session_state["cmp_resp"] = store
        else:
            prev = st.session_state.get("cmp_resp")
            if prev and prev.get("ids") == (lid, rid) and not same:
                for side, tag in (("L", "좌측"), ("R", "우측")):
                    if prev.get(side):
                        show(slots[side], f"{tag} 답변", prev[side])
                    elif prev["err"].get(side):
                        with slots[side]:
                            st.error(prev["err"][side])


# ============================================================
# 라우팅
# ============================================================
if menu == M_DOCS:
    render_docs_screen()
elif menu == M_JOB:
    render_job_screen()
elif menu == M_RESULT:
    render_result_screen()
elif menu == M_RAG:
    render_rag_screen()
elif menu == M_CMP:
    render_compare_screen()

if POLL_AGAIN:
    time.sleep(2)
    st.rerun()
