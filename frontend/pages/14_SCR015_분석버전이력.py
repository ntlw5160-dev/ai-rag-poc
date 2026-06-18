import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-015 분석 버전 이력", layout="wide")
init_session()
require_login()

st.title("SCR-015 분석 버전 이력")
st.caption("API-RSLT-005/006, API-ANL-004")

analysis_id = st.number_input("analysis_id", min_value=1, step=1, value=st.session_state.get("selected_analysis_id") or 1)

if st.button("버전 목록 조회", type="primary"):
    try:
        st.session_state.analysis_versions = api.list_analysis_versions(int(analysis_id))
    except Exception as exc:
        show_api_error(exc)

versions = st.session_state.get("analysis_versions", [])
if versions:
    st.dataframe(versions, use_container_width=True)
    version_id = st.number_input("상세 analysis_version_id", min_value=1, step=1, value=int(versions[0]["analysis_version_id"]))
    if st.button("버전 상세 조회"):
        try:
            detail = api.get_analysis_version(int(version_id))
            st.session_state.selected_analysis_version_id = detail["analysis_version_id"]
            st.json(detail)
            for item in detail.get("results", []):
                st.subheader(item["result_type_code"])
                st.markdown(item["result_html"], unsafe_allow_html=True)
        except Exception as exc:
            show_api_error(exc)
