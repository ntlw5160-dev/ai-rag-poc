import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-006 분석결과", layout="wide")
init_session()
require_login()

st.title("SCR-006 분석결과")
st.caption("분석 항목별 HTML 결과 확인 · 수정 · 재분석 · 저장")

version_id = st.number_input(
    "analysis_version_id",
    min_value=1,
    step=1,
    value=int(st.session_state.get("selected_analysis_version_id") or 1),
)
analysis_id = st.number_input(
    "analysis_id",
    min_value=1,
    step=1,
    value=int(st.session_state.get("selected_analysis_id") or 1),
)

if st.button("결과 불러오기 · API-RSLT-001"):
    try:
        st.session_state.analysis_results = api.get_analysis_results(int(version_id))
    except Exception as exc:
        show_api_error(exc)

data = st.session_state.get("analysis_results")
if not data:
    st.info("analysis_version_id를 입력하고 결과를 불러오세요.")
    st.stop()

try:
    result_types = api.get_result_types()
except Exception:
    result_types = [{"code": c, "name": c} for c in ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]]

code_to_name = {r["code"]: r.get("name", r["code"]) for r in result_types}
tabs = st.tabs([code_to_name.get(r["result_type_code"], r["result_type_code"]) for r in data["results"]])
edit_htmls: dict[str, str] = {}

for tab, item in zip(tabs, data["results"]):
    with tab:
        st.markdown(item["result_html"], unsafe_allow_html=True)
        edit_htmls[item["result_type_code"]] = st.text_area(
            "수정 HTML",
            value=item["result_html"],
            height=200,
            key=f"html_{item['result_type_code']}",
        )

st.divider()
st.subheader("저장 · 재분석")
version_memo = st.text_input("버전 메모 / 변경 사유", value="사용자 수정")
change_reason = st.text_input("change_reason", value="내용 수정")

c1, c2, c3 = st.columns(3)
with c1:
    if st.button("분석결과 저장 · API-RSLT-002", type="primary"):
        try:
            result = api.manual_edit(
                {
                    "analysis_id": int(analysis_id),
                    "version_memo": version_memo,
                    "change_reason": change_reason,
                    "result_htmls": edit_htmls,
                    "created_by": st.session_state.user_id,
                }
            )
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.success(result["message"])
        except Exception as exc:
            show_api_error(exc)

with c2:
    reanalysis_reason = st.text_area("재분석 의견", key="reanalysis_reason", height=80)
    if st.button("재분석 요청 · API-RSLT-003"):
        try:
            req = api.create_reanalysis_request(
                {
                    "analysis_id": int(analysis_id),
                    "requested_by": st.session_state.user_id,
                    "reason": reanalysis_reason or "재분석 요청",
                }
            )
            st.session_state.selected_reanalysis_request_id = req["request_id"]
            st.success(f"request_id={req['request_id']}")
        except Exception as exc:
            show_api_error(exc)

with c3:
    request_id = st.number_input(
        "request_id",
        min_value=1,
        step=1,
        value=int(st.session_state.get("selected_reanalysis_request_id") or 1),
    )
    if st.button("재분석 실행 · API-RSLT-004"):
        try:
            result = api.run_reanalysis(int(request_id), {"version_memo": "재분석 결과"})
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.success("재분석이 완료되었습니다.")
            st.json(result)
        except Exception as exc:
            show_api_error(exc)

st.divider()
n1, n2 = st.columns(2)
n1.page_link("pages/5_SCR005_메인.py", label="메인으로")
n2.page_link("pages/7_SCR007_분석결과조회.py", label="분석결과 조회")
