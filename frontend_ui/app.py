
import os
from typing import Optional

import pandas as pd
import requests
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

API_BASE_URL = os.getenv("API_BASE_URL", "http://10.11.11.12:8000/api/v1").rstrip("/")
HEALTH_URL = os.getenv("HEALTH_URL", "http://10.11.11.12:8000/health")

st.set_page_config(
    page_title="AI RAG 검증 UI (1차: Docling)",
    page_icon="📄",
    layout="wide",
)


# ============================================================
# API 호출 유틸리티
# ============================================================
def get_headers() -> dict:
    token = st.session_state.get("access_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def fetch_health() -> tuple[bool, dict]:
    try:
        r = requests.get(HEALTH_URL, timeout=4)
        return r.status_code == 200, r.json()
    except Exception as e:
        return False, {"error": str(e)}


def fetch_documents() -> list[dict]:
    r = requests.get(f"{API_BASE_URL}/documents", headers=get_headers(), timeout=10)
    r.raise_for_status()
    return r.json().get("documents", [])


def fetch_results(document_id: int) -> list[dict]:
    r = requests.get(
        f"{API_BASE_URL}/documents/{document_id}/results",
        headers=get_headers(),
        timeout=10,
    )
    r.raise_for_status()
    return r.json().get("results", [])


def fetch_chunks(result_id: int, element_type: Optional[str] = None, ocr_warn: bool = False) -> list[dict]:
    params = {}
    if element_type and element_type != "전체":
        params["element_type"] = element_type
    if ocr_warn:
        params["ocr_warning_only"] = "true"
    r = requests.get(
        f"{API_BASE_URL}/results/{result_id}/chunks",
        params=params,
        headers=get_headers(),
        timeout=15,
    )
    r.raise_for_status()
    return r.json().get("chunks", [])


def fetch_jobs(document_id: Optional[int] = None) -> list[dict]:
    params = {"document_id": document_id} if document_id else {}
    r = requests.get(f"{API_BASE_URL}/jobs", params=params, headers=get_headers(), timeout=10)
    r.raise_for_status()
    return r.json().get("jobs", [])


def fetch_queries(limit: int = 20) -> list[dict]:
    r = requests.get(
        f"{API_BASE_URL}/rag/queries",
        params={"limit": limit},
        headers=get_headers(),
        timeout=10,
    )
    r.raise_for_status()
    return r.json().get("queries", [])


# ============================================================
# 세션 초기화
# ============================================================
if "access_token" not in st.session_state:
    st.session_state["access_token"] = None
if "user" not in st.session_state:
    st.session_state["user"] = None
if "last_rag_resp" not in st.session_state:
    st.session_state["last_rag_resp"] = None


# ============================================================
# SCR-01: 로그인 및 서버 상태 점검
# ============================================================
def render_login():
    st.title("📄 AI 문서전처리 · RAG 검증 UI (1차: Docling)")
    st.caption("KURE-v1 (0.55) → bge-reranker-v2-m3 (0.30) → qwen3:8b (num_ctx=4096, temp=0.0)")

    col1, col2 = st.columns([1.1, 1])
    with col1:
        st.subheader("1. 서버 연결 상태")
        ok, data = fetch_health()
        if ok:
            svc = data.get("services", {})
            c1, c2, c3 = st.columns(3)
            c1.metric("FastAPI", svc.get("fastapi", "error"))
            c2.metric("Ollama", svc.get("ollama", "error"))
            c3.metric("PostgreSQL", svc.get("postgres", "error"))
            # st.json(
                {
                    "parser_type": data.get("parser_type"),
                    "embedding_model": data.get("embedding_model"),
                    "reranker_model": data.get("reranker_model"),
                    "llm_model": data.get("llm_model"),
                    "thresholds": data.get("thresholds"),
                }
            )
        else:
            st.error(f"노트북 2번 API 서버 연결 실패: {data.get('error')}")
            st.info(f"확인 주소: `{HEALTH_URL}`")

    with col2:
        st.subheader("2. 로그인 (SCR-01)")
        with st.form("login_form"):
            login_id = st.text_input("아이디", value="admin1")
            password = st.text_input("비밀번호", type="password", placeholder="예: admin1234!")
            submitted = st.form_submit_button("로그인", use_container_width=True, type="primary")

        if submitted:
            try:
                r = requests.post(
                    f"{API_BASE_URL}/auth/login",
                    json={"login_id": login_id.strip(), "password": password},
                    timeout=10,
                )
                if r.status_code == 200:
                    payload = r.json()
                    st.session_state["access_token"] = payload["access_token"]
                    st.session_state["user"] = payload["user"]
                    st.rerun()
                else:
                    st.error(f"로그인 실패 ({r.status_code}): {r.text}")
            except Exception as e:
                st.error(f"로그인 요청 오류: {e}")


if not st.session_state["access_token"]:
    render_login()
    st.stop()


# ============================================================
# 공통 사이드바
# ============================================================
user = st.session_state["user"] or {}
with st.sidebar:
    st.markdown(f"**{user.get('user_name', '사용자')}** (`{user.get('role', 'USER')}`)")
    if st.button("로그아웃", use_container_width=True):
        try:
            requests.post(f"{API_BASE_URL}/auth/logout", headers=get_headers(), timeout=5)
        except Exception:
            pass
        st.session_state["access_token"] = None
        st.session_state["user"] = None
        st.session_state["last_rag_resp"] = None
        st.rerun()

    st.divider()
    menu = st.radio(
        "메뉴",
        [
            "SCR-05 RAG 질문하기",
            "SCR-02 문서 목록·업로드",
            "SCR-03 분석 실행·이력",
            "SCR-04 결과·청크 조회",
            "SCR-06 버전 비교",
        ],
    )
    st.divider()
    ok, hdata = fetch_health()
    if ok:
        st.success("백엔드 연결 정상")
        st.caption(
            f"임베딩: {hdata.get('embedding_model')}\n"
            f"리랭커: {hdata.get('reranker_model')}\n"
            f"LLM: {hdata.get('llm_model')}"
        )
    else:
        st.error("백엔드 연결 끊김")


# ============================================================
# SCR-05: RAG 질문하기 (전체 참고 문서 자동 검색 + 이중 차단)
# ============================================================
if menu == "SCR-05 RAG 질문하기":
    st.header("SCR-05. 전체 문서 기반 RAG 질문하기")
    try:
        docs = fetch_documents()
    except Exception as e:
        st.error(f"문서 목록 조회 실패: {e}")
        docs = []

    with st.expander(f"현재 검색 가능한 참고 문서 목록 (총 {len(docs)}건)", expanded=False):
        if docs:
            st.dataframe(
                pd.DataFrame(docs)[
                    ["document_id", "file_name", "latest_result_id", "latest_result_version", "latest_chunk_count", "latest_embedding_model"]
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("등록된 문서가 없습니다.")

    with st.form("rag_form"):
        question = st.text_input(
            "질문 입력",
            placeholder="예: 여과집진시설에 부착해야 하는 측정기기와 설치 기준은 무엇인가요?",
        )
        c1, c2, c3 = st.columns(3)
        top_k = c1.slider("최종 근거 수 (top_n)", min_value=1, max_value=5, value=3)
        fetch_k = c2.slider("1차 후보 수 (fetch_k)", min_value=5, max_value=20, value=10)
        llm_model = c3.selectbox("답변 모델", ["qwen3:8b", "qwen3.5:4b"], index=0)
        ask_btn = st.form_submit_button("질문하기", type="primary", use_container_width=True)

    if ask_btn:
        if not question.strip():
            st.warning("질문을 입력해 주세요.")
        else:
            with st.spinner("1차 검색(KURE-v1) → 2차 재채점(bge-reranker) → LLM 답변 생성 중... (최대 1~2분)"):
                try:
                    r = requests.post(
                        f"{API_BASE_URL}/rag/ask",
                        json={
                            "question": question.strip(),
                            "result_id": None,
                            "top_k": top_k,
                            "fetch_k": fetch_k,
                            "asked_by": user.get("user_id", 1),
                            "llm_model": llm_model,
                        },
                        headers=get_headers(),
                        timeout=240,
                    )
                    if r.status_code == 200:
                        st.session_state["last_rag_resp"] = r.json()
                    else:
                        st.error(f"요청 실패 ({r.status_code}): {r.text}")
                except Exception as e:
                    st.error(f"RAG 호출 오류: {e}")

    resp = st.session_state.get("last_rag_resp")
    if resp:
        st.divider()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("근거 기반 여부", "PASS" if resp.get("is_grounded") else f"차단 ({resp.get('blocked_stage')})")
        m2.metric("1차 최고 유사도 (기준 0.55)", f"{resp.get('max_similarity', 0):.4f}")
        rr_score = resp.get("max_rerank_score")
        m3.metric("2차 리랭커 점수 (기준 0.30)", f"{rr_score:.4f}" if rr_score is not None else "-")
        m4.metric("응답 시간", f"{resp.get('latency_ms', 0) / 1000:.2f}초")

        if resp.get("is_grounded"):
            st.success(resp.get("answer", ""))
        else:
            st.warning(resp.get("answer", ""))

        st.subheader("검색된 근거 청크")
        for i, src in enumerate(resp.get("sources", []), 1):
            label = (
                f"근거 {i} | {src.get('file_name')} (p.{src.get('page_no')}) "
                f"| 1차: {src.get('vec_score')} | 2차: {src.get('rerank_score')}"
            )
            with st.expander(label, expanded=(i == 1)):
                st.text(src.get("content", ""))

    with st.expander("최근 질의 이력 (rag_query_logs)", expanded=False):
        if st.button("이력 새로고침"):
            pass
        try:
            qrows = fetch_queries(limit=20)
            if qrows:
                df_q = pd.DataFrame(qrows)[
                    ["query_log_id", "question", "is_grounded", "llm_model", "latency_ms", "created_at"]
                ]
                st.dataframe(df_q, use_container_width=True, hide_index=True)
            else:
                st.info("질의 이력이 없습니다.")
        except Exception as e:
            st.error(f"이력 조회 실패: {e}")


# ============================================================
# SCR-02: 문서 목록 조회 및 PDF 업로드
# ============================================================
elif menu == "SCR-02 문서 목록·업로드":
    st.header("SCR-02. 문서 등록 및 목록")
    uploaded = st.file_uploader("PDF 파일 선택 (50MB 이하)", type=["pdf"])
    if uploaded and st.button("문서 등록", type="primary"):
        try:
            files = {"file": (uploaded.name, uploaded.getvalue(), "application/pdf")}
            data = {"uploaded_by": user.get("user_id", 1)}
            r = requests.post(
                f"{API_BASE_URL}/documents",
                files=files,
                data=data,
                headers=get_headers(),
                timeout=30,
            )
            if r.status_code == 201:
                st.success(r.json().get("message", "등록 완료"))
            elif r.status_code == 409:
                st.warning(f"중복 문서 차단 (409): {r.json().get('detail')}")
            else:
                st.error(f"등록 실패 ({r.status_code}): {r.text}")
        except Exception as e:
            st.error(f"업로드 오류: {e}")

    st.subheader("등록된 문서 목록")
    try:
        docs = fetch_documents()
        if docs:
            st.dataframe(
                pd.DataFrame(docs)[
                    ["document_id", "file_name", "page_count", "doc_status", "latest_result_id", "latest_result_version", "latest_chunk_count", "latest_embedding_model"]
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("등록된 문서가 없습니다.")
    except Exception as e:
        st.error(f"목록 조회 실패: {e}")


# ============================================================
# SCR-03: 분석 실행 및 작업 이력
# ============================================================
elif menu == "SCR-03 분석 실행·이력":
    st.header("SCR-03. 전처리 분석 요청 및 이력")
    docs = fetch_documents()
    if docs:
        doc_map = {f"[{d['document_id']}] {d['file_name']}": d["document_id"] for d in docs}
        sel_label = st.selectbox("분석할 문서 선택", list(doc_map.keys()))
        c1, c2, c3 = st.columns(3)
        strategy = c1.selectbox("청킹 전략", ["BY_TITLE", "AUTO", "FIXED_SIZE"])
        chunk_size = c2.number_input("청크 크기", min_value=200, max_value=4000, value=1000, step=100)
        chunk_overlap = c3.number_input("오버랩", min_value=0, max_value=1000, value=150, step=50)
        pdf_file = st.file_uploader("분석용 PDF 첨부 (노트북 2에 파일 없을 때 필요)", type=["pdf"], key="job_pdf")

        if st.button("분석 요청 (POST /api/v1/jobs)", type="primary"):
            try:
                data = {
                    "document_id": doc_map[sel_label],
                    "chunk_strategy": strategy,
                    "chunk_size": int(chunk_size),
                    "chunk_overlap": int(chunk_overlap),
                    "requested_by": user.get("user_id", 1),
                }
                files = (
                    {"file": (pdf_file.name, pdf_file.getvalue(), "application/pdf")}
                    if pdf_file
                    else None
                )
                r = requests.post(
                    f"{API_BASE_URL}/jobs",
                    data=data,
                    files=files,
                    headers=get_headers(),
                    timeout=30,
                )
                if r.status_code == 202:
                    st.success(f"접수 완료: job_id={r.json()['job']['job_id']}")
                else:
                    st.error(f"요청 실패 ({r.status_code}): {r.text}")
            except Exception as e:
                st.error(f"분석 요청 오류: {e}")

    st.subheader("최근 작업 이력")
    if st.button("작업 이력 새로고침"):
        pass
    try:
        jobs = fetch_jobs()
        if jobs:
            st.dataframe(
                pd.DataFrame(jobs)[
                    ["job_id", "document_id", "file_name", "status", "current_step", "progress_pct", "requested_at"]
                ],
                use_container_width=True,
                hide_index=True,
            )
    except Exception as e:
        st.error(f"작업 이력 조회 실패: {e}")


# ============================================================
# SCR-04: 분석 결과 및 청크 조회
# ============================================================
elif menu == "SCR-04 결과·청크 조회":
    st.header("SCR-04. 분석 결과 · 청크 · 내보내기")
    docs = fetch_documents()
    if not docs:
        st.info("등록된 문서가 없습니다.")
        st.stop()

    doc_map = {f"[{d['document_id']}] {d['file_name']}": d["document_id"] for d in docs}
    sel_doc = st.selectbox("문서 선택", list(doc_map.keys()))
    results = fetch_results(doc_map[sel_doc])
    if not results:
        st.info("이 문서의 분석 결과가 아직 없습니다.")
        st.stop()

    res_map = {
        f"v{r['result_version']} (result_id={r['result_id']}, {r['embedding_model']}, {r['chunk_count']}청크)": r["result_id"]
        for r in results
    }
    sel_res = st.selectbox("결과 버전 선택", list(res_map.keys()))
    rid = res_map[sel_res]

    f1, f2, f3, f4 = st.columns([1.2, 1, 1, 1])
    etype = f1.selectbox("유형 필터", ["전체", "TEXT", "TABLE", "OCR"])
    warn_only = f2.checkbox("OCR 경고만")
    with f3:
        st.link_button("CSV 다운로드", f"{API_BASE_URL}/results/{rid}/export?fmt=csv", use_container_width=True)
    with f4:
        st.link_button("MD 다운로드", f"{API_BASE_URL}/results/{rid}/export?fmt=md", use_container_width=True)

    chunks = fetch_chunks(rid, element_type=etype, ocr_warn=warn_only)
    st.caption(f"조회된 청크 수: {len(chunks)}개")
    for ch in chunks:
        warn_badge = " [OCR 경고]" if ch.get("is_ocr_warning") else ""
        title = f"#{ch['chunk_index']} | p.{ch['page_no']} | {ch['element_type']}{warn_badge} | {ch.get('section_title')}"
        with st.expander(title, expanded=False):
            st.text(ch.get("content", ""))


# ============================================================
# SCR-06: 버전별 결과 2단 비교
# ============================================================
elif menu == "SCR-06 버전 비교":
    st.header("SCR-06. 동일 문서 버전 2단 비교")
    docs = fetch_documents()
    if not docs:
        st.info("등록된 문서가 없습니다.")
        st.stop()

    doc_map = {f"[{d['document_id']}] {d['file_name']}": d["document_id"] for d in docs}
    sel_doc = st.selectbox("비교할 문서 선택", list(doc_map.keys()))
    results = fetch_results(doc_map[sel_doc])
    if len(results) < 2:
        st.warning("비교하려면 분석 결과가 2개 버전 이상 필요합니다.")
        st.stop()

    res_map = {
        f"v{r['result_version']} (id={r['result_id']}, {r['embedding_model']}, {r['chunk_count']}청크)": r
        for r in results
    }
    labels = list(res_map.keys())
    left_col, right_col = st.columns(2)
    with left_col:
        l_lbl = st.selectbox("좌측 버전 (예: 신규)", labels, index=0, key="cmp_l")
        l_meta = res_map[l_lbl]
        st.metric("청크 수", l_meta["chunk_count"])
        l_chunks = fetch_chunks(l_meta["result_id"])
        st.dataframe(
            pd.DataFrame(l_chunks)[["chunk_index", "page_no", "element_type", "content"]],
            use_container_width=True,
            hide_index=True,
            height=420,
        )

    with right_col:
        r_lbl = st.selectbox("우측 버전 (예: 기존)", labels, index=1, key="cmp_r")
        r_meta = res_map[r_lbl]
        st.metric("청크 수", r_meta["chunk_count"])
        r_chunks = fetch_chunks(r_meta["result_id"])
        st.dataframe(
            pd.DataFrame(r_chunks)[["chunk_index", "page_no", "element_type", "content"]],
            use_container_width=True,
            hide_index=True,
            height=420,
        )