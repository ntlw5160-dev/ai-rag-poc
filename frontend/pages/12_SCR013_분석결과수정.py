import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-013 분석 결과 수정", layout="wide")
init_session()
require_login()

st.title("SCR-013 분석 결과 수정")
st.caption("API-RSLT-002 POST /analysis-results/manual-edit")

analysis_id = st.number_input("analysis_id", min_value=1, step=1, value=st.session_state.get("selected_analysis_id") or 1)
version_memo = st.text_input("version_memo", value="사용자 수동 수정")
change_reason = st.text_input("change_reason", value="내용 수정")

try:
    result_types = api.get_result_types()
except Exception:
    result_types = [{"code": c} for c in ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]]

result_htmls: dict[str, str] = {}
for rt in result_types:
    code = rt["code"]
    result_htmls[code] = st.text_area(
        f"{code} HTML",
        value=f"<p>{rt.get('name', code)} 수정 내용</p>",
        height=120,
        key=f"edit_{code}",
    )

if st.button("수정 저장", type="primary"):
    payload = {
        "analysis_id": int(analysis_id),
        "version_memo": version_memo,
        "change_reason": change_reason,
        "result_htmls": result_htmls,
        "created_by": st.session_state.user_id,
    }
    try:
        result = api.manual_edit(payload)
        st.session_state.selected_analysis_version_id = result["analysis_version_id"]
        st.success(result["message"])
        st.json(result)
    except Exception as exc:
        show_api_error(exc)
