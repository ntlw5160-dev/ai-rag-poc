import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-014 재분석 요청", layout="wide")
init_session()
require_login()

st.title("SCR-014 재분석 요청")
st.caption("API-RSLT-003/004")

analysis_id = st.number_input("analysis_id", min_value=1, step=1, value=st.session_state.get("selected_analysis_id") or 1)
reason = st.text_area("reason", value="추가 재분석 요청")

if st.button("재분석 요청 등록", type="primary"):
    try:
        req = api.create_reanalysis_request(
            {"analysis_id": int(analysis_id), "requested_by": st.session_state.user_id, "reason": reason}
        )
        st.session_state.selected_reanalysis_request_id = req["request_id"]
        st.success(f"request_id={req['request_id']}")
        st.json(req)
    except Exception as exc:
        show_api_error(exc)

request_id = st.number_input(
    "request_id",
    min_value=1,
    step=1,
    value=st.session_state.get("selected_reanalysis_request_id") or 1,
)
version_memo = st.text_input("version_memo", value="재분석 결과")

if st.button("재분석 실행"):
    try:
        result = api.run_reanalysis(int(request_id), {"version_memo": version_memo})
        st.session_state.selected_analysis_version_id = result["analysis_version_id"]
        st.success("재분석이 완료되었습니다.")
        st.json(result)
    except Exception as exc:
        show_api_error(exc)
