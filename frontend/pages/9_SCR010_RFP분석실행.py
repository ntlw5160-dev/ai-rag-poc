import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-010 RFP 분석 실행", layout="wide")
init_session()
require_login()

st.title("SCR-010 RFP 분석 실행")
st.caption("API-ANL-001 POST /analyses/run")

document_id = st.number_input("RFP document_id", min_value=1, step=1, value=st.session_state.get("selected_document_id") or 1)
memo = st.text_area("memo")

if st.button("분석 실행", type="primary"):
    try:
        result = api.run_analysis(int(document_id), st.session_state.user_id, memo or None)
        st.session_state.selected_analysis_id = result["analysis_id"]
        st.session_state.selected_analysis_version_id = result["analysis_version_id"]
        st.success("분석이 완료되었습니다.")
        st.json(result)
    except Exception as exc:
        show_api_error(exc)
