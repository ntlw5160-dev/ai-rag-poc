import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-011 분석 진행 상태", layout="wide")
init_session()
require_login()

st.title("SCR-011 분석 진행 상태")
st.caption("API-ANL-002/003, API-ANL-004")

analysis_id = st.number_input(
    "analysis_id",
    min_value=1,
    step=1,
    value=st.session_state.get("selected_analysis_id") or 1,
)

c1, c2 = st.columns(2)
with c1:
    if st.button("상태 조회"):
        try:
            st.json(api.get_analysis_status(int(analysis_id)))
        except Exception as exc:
            show_api_error(exc)
with c2:
    if st.button("분석 중단"):
        try:
            st.json(api.cancel_analysis(int(analysis_id)))
        except Exception as exc:
            show_api_error(exc)

st.divider()
project_id = st.number_input("이력 project_id 필터", min_value=0, step=1, value=0)
document_id = st.number_input("이력 document_id 필터", min_value=0, step=1, value=0)
if st.button("분석 이력 조회"):
    params = {}
    if project_id:
        params["project_id"] = int(project_id)
    if document_id:
        params["document_id"] = int(document_id)
    try:
        st.session_state.analyses = api.list_analyses(**params)
    except Exception as exc:
        show_api_error(exc)

if st.session_state.get("analyses"):
    st.dataframe(st.session_state.analyses, use_container_width=True)
