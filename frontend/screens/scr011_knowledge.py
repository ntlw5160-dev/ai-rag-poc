import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from ui import hero
from utils import init_session, require_admin, show_api_error

init_session()
require_admin()

hero("Knowledge management", "Register reference PDFs and build searchable knowledge chunks.")

project_id = st.number_input("project_id", min_value=1, step=1, value=int(st.session_state.get("selected_project_id") or 1))

upload_col, job_col = st.columns(2, gap="large")

with upload_col:
    st.subheader("Reference document")
    uploaded = st.file_uploader("PDF file", type=["pdf"])
    doc_type = st.selectbox("Document type", ["PROPOSAL", "COMPANY"])
    title = st.text_input("Document name", value=uploaded.name if uploaded else "")
    if st.button("Register document", type="primary", use_container_width=True) and uploaded:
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

with job_col:
    st.subheader("Knowledge build")
    document_id = st.number_input(
        "document_id",
        min_value=1,
        step=1,
        value=int(st.session_state.get("selected_document_id") or 1),
    )
    c1, c2 = st.columns(2)
    with c1:
        if st.button("Build", type="primary", use_container_width=True):
            try:
                job = api.build_knowledge(int(document_id), st.session_state.user_id)
                st.session_state.selected_knowledge_job_id = job["knowledge_job_id"]
                st.success(f"Status: {job['status']} - Chunks: {job['chunk_count']}")
            except Exception as exc:
                show_api_error(exc)
    with c2:
        if st.button("List jobs", use_container_width=True):
            try:
                st.session_state.knowledge_jobs = api.list_knowledge_jobs(document_id=int(document_id))
            except Exception as exc:
                show_api_error(exc)

jobs = st.session_state.get("knowledge_jobs", [])
if jobs:
    st.divider()
    st.subheader("Knowledge jobs")
    st.dataframe(jobs, use_container_width=True, hide_index=True)
    job_id = int(jobs[0]["knowledge_job_id"])
    page_link(P.SCR012_KNOWLEDGE_DETAIL, label=f"Open detail (job_id={job_id})", icon=":material/search_insights:")

st.divider()
page_link(P.SCR008_ADMIN, label="Admin home", icon=":material/admin_panel_settings:")
