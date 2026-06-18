import streamlit as st

from api_client import api
from utils import init_session, require_admin, show_api_error

st.set_page_config(page_title="SCR-011 지식관리", layout="wide")
init_session()
require_admin()

st.title("SCR-011 지식관리")
st.caption("참고문서 등록 · 지식화 실행 · 상태 관리 (제안서/회사자료)")

project_id = st.number_input("project_id", min_value=1, step=1, value=int(st.session_state.get("selected_project_id") or 1))

st.subheader("참고문서 등록 · API-DOC-001")
uploaded = st.file_uploader("PDF (PROPOSAL/COMPANY)", type=["pdf"])
doc_type = st.selectbox("document_type_code", ["PROPOSAL", "COMPANY"])
title = st.text_input("문서명", value=uploaded.name if uploaded else "")
if st.button("참고문서 등록") and uploaded:
    try:
        result = api.upload_document(
            {
                "project_id": str(project_id),
                "document_type_code": doc_type,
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
st.subheader("지식화 · API-KNW-001/003")
document_id = st.number_input("document_id", min_value=1, step=1, value=int(st.session_state.get("selected_document_id") or 1))
keyword = st.text_input("문서명 검색 (목록 필터용 document_id 사용)")

c1, c2 = st.columns(2)
with c1:
    if st.button("지식화 실행", type="primary"):
        try:
            job = api.build_knowledge(int(document_id), st.session_state.user_id)
            st.session_state.selected_knowledge_job_id = job["knowledge_job_id"]
            st.success(f"status={job['status']}, chunks={job['chunk_count']}")
        except Exception as exc:
            show_api_error(exc)
with c2:
    if st.button("지식화 목록 조회"):
        try:
            st.session_state.knowledge_jobs = api.list_knowledge_jobs(document_id=int(document_id))
        except Exception as exc:
            show_api_error(exc)

jobs = st.session_state.get("knowledge_jobs", [])
if jobs:
    st.dataframe(jobs, use_container_width=True)
    job_id = int(jobs[0]["knowledge_job_id"])
    st.page_link("pages/12_SCR012_지식화상세.py", label=f"SCR-012 상세 (job_id={job_id})")

st.page_link("pages/8_SCR008_관리자.py", label="관리자 홈")
