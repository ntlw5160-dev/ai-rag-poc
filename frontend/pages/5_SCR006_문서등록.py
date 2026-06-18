import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-006 문서 등록", layout="wide")
init_session()
require_login()

st.title("SCR-006 문서 등록")
st.caption("API-DOC-001 POST /documents/upload")

try:
    doc_types = api.get_document_types()
except Exception:
    doc_types = [{"code": "RFP"}, {"code": "PROPOSAL"}, {"code": "COMPANY"}]

project_id = st.number_input("project_id", min_value=1, step=1, value=st.session_state.get("selected_project_id") or 1)
doc_type = st.selectbox("document_type_code", [d["code"] for d in doc_types])
title = st.text_input("문서 제목")
description = st.text_input("설명", value="")
uploaded = st.file_uploader("PDF 파일", type=["pdf"])

if st.button("업로드", type="primary") and uploaded:
    try:
        result = api.upload_document(
            {
                "project_id": str(int(project_id)),
                "document_type_code": doc_type,
                "title": title or uploaded.name,
                "uploader_id": str(st.session_state.user_id),
                "description": description,
            },
            uploaded.name,
            uploaded.getvalue(),
        )
        st.session_state.selected_document_id = result["document_id"]
        st.success(result["message"])
        st.write(result)
    except Exception as exc:
        show_api_error(exc)
