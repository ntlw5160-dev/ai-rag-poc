import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import build_document_options, init_session, load_projects, require_admin, show_api_error

init_session()
require_admin()

hero("지식화 결과 상세보기", "프로젝트와 문서를 선택해 지식화 작업 상태 및 생성된 청크를 확인합니다.")

status_labels = {
    "PENDING": "대기",
    "QUEUED": "대기",
    "IN_PROGRESS": "진행 중",
    "COMPLETED": "완료",
    "FAILED": "실패",
}

try:
    projects = st.session_state.get("projects") or load_projects()
except Exception as exc:
    show_api_error(exc)
    projects = []

if not projects:
    st.info("먼저 프로젝트를 생성해 주세요.")
    if st.button("지식 관리로 돌아가기", type="primary"):
        st.switch_page(P.SCR011_KNOWLEDGE)
    st.stop()

project_labels = {
    f"{project['project_id']} - {project['project_name']}": project["project_id"]
    for project in projects
}
default_project_label = next(
    (
        label
        for label, selected_id in project_labels.items()
        if selected_id == st.session_state.get("selected_project_id")
    ),
    next(iter(project_labels)),
)

project_col, job_col, document_col = st.columns(3, gap="medium")
with project_col:
    selected_project_label = st.selectbox(
        "프로젝트명",
        list(project_labels),
        index=list(project_labels).index(default_project_label),
    )
project_id = project_labels[selected_project_label]
st.session_state.selected_project_id = project_id

try:
    project_documents = api.list_documents(project_id=project_id)
except Exception as exc:
    show_api_error(exc)
    project_documents = []

if not project_documents:
    st.info("선택한 프로젝트에 등록된 문서가 없습니다.")
    if st.button("지식 관리로 돌아가기", type="primary"):
        st.switch_page(P.SCR011_KNOWLEDGE)
    st.stop()

document_options = build_document_options(project_documents)
document_labels = {label: selected_id for label, selected_id in document_options}
default_document_label = next(
    (
        label
        for label, selected_id in document_options
        if selected_id == st.session_state.get("selected_document_id")
    ),
    document_options[0][0],
)
with document_col:
    selected_document_label = st.selectbox(
        "문서명",
        list(document_labels),
        index=list(document_labels).index(default_document_label),
    )
document_id = document_labels[selected_document_label]
st.session_state.selected_document_id = document_id

try:
    jobs = api.list_knowledge_jobs(document_id=document_id)
except Exception as exc:
    show_api_error(exc)
    jobs = []

if not jobs:
    st.info("선택한 문서의 지식화 작업 이력이 없습니다.")
    if st.button("지식 관리로 돌아가기", type="primary"):
        st.switch_page(P.SCR011_KNOWLEDGE)
    st.stop()

job_labels = {
    f"{job['knowledge_job_id']} · {status_labels.get(job['status'], job['status'])}": job["knowledge_job_id"]
    for job in jobs
}
default_job_label = next(
    (
        label
        for label, selected_id in job_labels.items()
        if selected_id == st.session_state.get("selected_knowledge_job_id")
    ),
    next(iter(job_labels)),
)
with job_col:
    selected_job_label = st.selectbox(
        "지식화 고유번호",
        list(job_labels),
        index=list(job_labels).index(default_job_label),
    )
job_id = job_labels[selected_job_label]
st.session_state.selected_knowledge_job_id = job_id

selection_key = f"{project_id}:{document_id}:{job_id}"
if st.button("작업 상세", type="primary"):
    try:
        st.session_state.knowledge_job_detail = api.get_knowledge_job(job_id)
        st.session_state.knowledge_chunks = api.list_knowledge_chunks(job_id)
        st.session_state.knowledge_detail_key = selection_key
    except Exception as exc:
        show_api_error(exc)

job = st.session_state.get("knowledge_job_detail")
if job and st.session_state.get("knowledge_detail_key") == selection_key:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("상태", status_labels.get(job["status"], job["status"]))
    c2.metric("청크 수", job["chunk_count"])
    c3.metric("임베딩 수", job["embedding_count"])
    c4.caption("문서명")
    c4.write(selected_document_label)

    if job.get("error_message"):
        st.error(job["error_message"])

    st.subheader("청크 목록")
    chunks = st.session_state.get("knowledge_chunks", [])
    if chunks:
        st.dataframe(
            [
                {
                    "청크 번호": chunk["chunk_no"],
                    "페이지": chunk.get("page_no"),
                    "구역": chunk.get("section_title"),
                    "내용 미리보기": chunk["chunk_text"][:180],
                }
                for chunk in chunks
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("생성된 청크가 없습니다.")

st.divider()
if st.button("지식 관리로 돌아가기", use_container_width=True):
    st.switch_page(P.SCR011_KNOWLEDGE)