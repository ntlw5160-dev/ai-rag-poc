import streamlit as st

from api_client import api
from utils import init_session, load_dashboard_summary, require_login, show_api_error

st.set_page_config(page_title="SCR-005 메인", layout="wide")
init_session()
require_login()

st.title("SCR-005 메인 페이지")
st.caption("RFP 파일 업로드, 분석 실행, 주요 메뉴 이동 · PoC 핵심 진입 화면")

# --- 현황 카드 (화면정의서: RFP/참고문서/분석완료/분석대기) ---
try:
    summary = load_dashboard_summary()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("RFP 문서", summary["rfp_count"])
    c2.metric("참고 문서", summary["ref_count"])
    c3.metric("분석 완료", summary["completed_count"])
    c4.metric("분석 대기/진행", summary["pending_count"])
except Exception as exc:
    show_api_error(exc)

st.divider()

# --- 사업 선택/생성 (documents.project_id 필수) ---
st.subheader("사업 선택")
projects = st.session_state.get("projects") or []
if st.button("사업 목록 불러오기"):
    try:
        st.session_state.projects = api.list_projects()
        projects = st.session_state.projects
    except Exception as exc:
        show_api_error(exc)

if not projects:
    with st.form("new_project"):
        pname = st.text_input("새 사업명", value="PoC 사업")
        pdesc = st.text_input("설명", value="RFP 분석 PoC")
        if st.form_submit_button("사업 생성 · API-PRJ-001"):
            try:
                p = api.create_project(
                    {"project_name": pname, "description": pdesc, "created_by": st.session_state.user_id}
                )
                st.session_state.selected_project_id = p["project_id"]
                st.session_state.projects = [p]
                st.success(f"사업 생성: {p['project_id']}")
            except Exception as exc:
                show_api_error(exc)
else:
    labels = {f"{p['project_id']} · {p['project_name']}": p["project_id"] for p in projects}
    selected = st.selectbox("project_id", list(labels.keys()))
    st.session_state.selected_project_id = labels[selected]

project_id = st.session_state.selected_project_id or 1

st.divider()

# --- RFP 업로드 ---
st.subheader("RFP 파일 업로드 · API-DOC-001")
uploaded = st.file_uploader("PDF 파일만 업로드", type=["pdf"])
title = st.text_input("문서 제목", value=uploaded.name if uploaded else "")
if st.button("업로드", type="primary") and uploaded:
    try:
        result = api.upload_document(
            {
                "project_id": str(project_id),
                "document_type_code": "RFP",
                "title": title or uploaded.name,
                "uploader_id": str(st.session_state.user_id),
            },
            uploaded.name,
            uploaded.getvalue(),
        )
        st.session_state.selected_document_id = result["document_id"]
        st.success(result["message"])
    except Exception as exc:
        show_api_error(exc)

st.divider()

# --- 분석 실행 ---
st.subheader("RFP 분석 · API-ANL-001")
doc_id = st.number_input(
    "RFP document_id",
    min_value=1,
    step=1,
    value=int(st.session_state.get("selected_document_id") or 1),
)
memo = st.text_input("분석 메모")
col_a, col_b, col_c = st.columns(3)
with col_a:
    if st.button("분석 실행", type="primary"):
        try:
            result = api.run_analysis(int(doc_id), st.session_state.user_id, memo or None)
            st.session_state.selected_analysis_id = result["analysis_id"]
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.success("분석이 완료되었습니다.")
            st.json(result)
        except Exception as exc:
            show_api_error(exc)
with col_b:
    if st.button("상태 조회 · API-ANL-002"):
        aid = st.session_state.get("selected_analysis_id") or doc_id
        try:
            st.json(api.get_analysis_status(int(aid)))
        except Exception as exc:
            show_api_error(exc)
with col_c:
    if st.button("분석 중단 · API-ANL-003"):
        aid = st.session_state.get("selected_analysis_id")
        if aid:
            try:
                st.json(api.cancel_analysis(int(aid)))
            except Exception as exc:
                show_api_error(exc)

st.divider()
st.markdown("**빠른 이동**")
l1, l2, l3 = st.columns(3)
l1.page_link("pages/6_SCR006_분석결과.py", label="SCR-006 분석결과")
l2.page_link("pages/7_SCR007_분석결과조회.py", label="SCR-007 분석결과 조회")
l3.page_link("pages/8_SCR008_관리자.py", label="SCR-008 관리자") if st.session_state.role == "ADMIN" else l3.write("")
