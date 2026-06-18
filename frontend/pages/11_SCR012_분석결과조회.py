import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-012 분석 결과 조회", layout="wide")
init_session()
require_login()

st.title("SCR-012 분석 결과 조회")
st.caption("API-RSLT-001 GET /analysis-results")

version_id = st.number_input(
    "analysis_version_id",
    min_value=1,
    step=1,
    value=st.session_state.get("selected_analysis_version_id") or 1,
)

if st.button("결과 조회", type="primary"):
    try:
        data = api.get_analysis_results(int(version_id))
        st.session_state.analysis_results = data
    except Exception as exc:
        show_api_error(exc)

data = st.session_state.get("analysis_results")
if data:
    for item in data["results"]:
        st.subheader(f"{item['result_type_code']} - {item.get('type_name', '')}")
        st.markdown(item["result_html"], unsafe_allow_html=True)
        st.divider()
