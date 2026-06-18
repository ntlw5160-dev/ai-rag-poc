import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-008 참고지식 관리", layout="wide")
init_session()
require_login()

st.title("SCR-008 참고지식 관리")
st.caption("API-KNW-001/002/003/005")

document_id = st.number_input(
    "document_id (PROPOSAL/COMPANY)",
    min_value=1,
    step=1,
    value=st.session_state.get("selected_document_id") or 1,
)

c1, c2, c3 = st.columns(3)
with c1:
    if st.button("지식화 실행", type="primary"):
        try:
            job = api.build_knowledge(int(document_id), st.session_state.user_id)
            st.session_state.last_knowledge_job_id = job["knowledge_job_id"]
            st.success(f"job_id={job['knowledge_job_id']}, status={job['status']}")
            st.json(job)
        except Exception as exc:
            show_api_error(exc)
with c2:
    if st.button("재지식화"):
        try:
            job = api.rebuild_knowledge(int(document_id), st.session_state.user_id, reason="재지식화")
            st.success(f"job_id={job['knowledge_job_id']}")
            st.json(job)
        except Exception as exc:
            show_api_error(exc)
with c3:
    status = st.selectbox("상태 필터", ["", "PENDING", "IN_PROGRESS", "COMPLETED", "FAILED"])

if st.button("지식화 목록 조회"):
    params = {"document_id": int(document_id)}
    if status:
        params["status"] = status
    try:
        st.session_state.knowledge_jobs = api.list_knowledge_jobs(**params)
    except Exception as exc:
        show_api_error(exc)

jobs = st.session_state.get("knowledge_jobs", [])
if jobs:
    st.dataframe(jobs, use_container_width=True)
    job_id = st.number_input("상세 job_id", min_value=1, step=1, value=int(jobs[0]["knowledge_job_id"]))
    if st.button("작업 상세"):
        try:
            st.json(api.get_knowledge_job(int(job_id)))
        except Exception as exc:
            show_api_error(exc)
