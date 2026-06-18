import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-007 문서 목록", layout="wide")
init_session()
require_login()

st.title("SCR-007 문서 목록/상세")
st.caption("API-DOC-002/003/004")

col1, col2, col3 = st.columns(3)
with col1:
    project_id = st.number_input("project_id 필터", min_value=0, step=1, value=0)
with col2:
    doc_type = st.selectbox("document_type_code", ["", "RFP", "PROPOSAL", "COMPANY"])
with col3:
    keyword = st.text_input("keyword")

if st.button("문서 목록 조회"):
    params = {}
    if project_id:
        params["project_id"] = int(project_id)
    if doc_type:
        params["document_type_code"] = doc_type
    if keyword:
        params["keyword"] = keyword
    try:
        st.session_state.documents = api.list_documents(**params)
    except Exception as exc:
        show_api_error(exc)

docs = st.session_state.get("documents", [])
if docs:
    st.dataframe(docs, use_container_width=True)
    document_id = st.number_input("document_id", min_value=1, step=1, value=int(docs[0]["document_id"]))
    c1, c2 = st.columns(2)
    with c1:
        if st.button("상세 조회"):
            try:
                detail = api.get_document(int(document_id))
                st.session_state.selected_document_id = detail["document_id"]
                st.json(detail)
            except Exception as exc:
                show_api_error(exc)
    with c2:
        if st.button("문서 삭제", type="secondary"):
            try:
                msg = api.delete_document(int(document_id))
                st.success(msg["message"])
            except Exception as exc:
                show_api_error(exc)
