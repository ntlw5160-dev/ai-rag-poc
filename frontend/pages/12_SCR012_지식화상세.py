import streamlit as st

from api_client import api
from utils import init_session, require_admin, show_api_error

st.set_page_config(page_title="SCR-012 지식화 상세", layout="wide")
init_session()
require_admin()

st.title("SCR-012 지식화 결과 상세보기")
st.caption("지식화 결과 · Chunk 목록 · API-KNW-002, GET /knowledge/jobs/{id}/chunks")

job_id = st.number_input(
    "knowledge_job_id",
    min_value=1,
    step=1,
    value=int(st.session_state.get("selected_knowledge_job_id") or 1),
)

if st.button("작업 상세 · API-KNW-002"):
    try:
        st.session_state.knowledge_job_detail = api.get_knowledge_job(int(job_id))
    except Exception as exc:
        show_api_error(exc)

job = st.session_state.get("knowledge_job_detail")
if job:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("상태", job["status"])
    c2.metric("청크 수", job["chunk_count"])
    c3.metric("임베딩 수", job["embedding_count"])
    c4.write(f"document_id: {job['document_id']}")
    if job.get("error_message"):
        st.error(job["error_message"])

if st.button("Chunk 목록"):
    try:
        chunks = api.list_knowledge_chunks(int(job_id))
        if chunks:
            st.dataframe(
                [
                    {
                        "chunk_id": c["chunk_id"],
                        "chunk_no": c["chunk_no"],
                        "page_no": c.get("page_no"),
                        "section_title": c.get("section_title"),
                        "preview": c["chunk_text"][:120],
                    }
                    for c in chunks
                ],
                use_container_width=True,
            )
        else:
            st.info("청크가 없습니다.")
    except Exception as exc:
        show_api_error(exc)

st.page_link("pages/11_SCR011_지식관리.py", label="지식관리로 돌아가기")
