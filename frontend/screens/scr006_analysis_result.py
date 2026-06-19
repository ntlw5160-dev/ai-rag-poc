import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import init_session, require_login, show_api_error

init_session()
require_login()

hero("Analysis results", "Review generated HTML, edit sections, and save a new result version.")

id_col, load_col = st.columns([1, 1], gap="large")
with id_col:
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
with load_col:
    st.caption("Load results by version ID after an analysis completes.")
    if st.button("Load results", type="primary", use_container_width=True):
        try:
            st.session_state.analysis_results = api.get_analysis_results(int(version_id))
        except Exception as exc:
            show_api_error(exc)

data = st.session_state.get("analysis_results")
if not data:
    st.info("Enter an analysis_version_id and load results.")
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
            "Editable HTML",
            value=item["result_html"],
            height=220,
            key=f"html_{item['result_type_code']}",
        )

st.divider()
st.subheader("Save and reanalyze")
version_memo = st.text_input("Version memo", value="User edit")
change_reason = st.text_input("Change reason", value="Content update")

c1, c2, c3 = st.columns(3)
with c1:
    if st.button("Save revision", type="primary", use_container_width=True):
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
    reanalysis_reason = st.text_area("Reanalysis note", key="reanalysis_reason", height=90)
    if st.button("Request reanalysis", use_container_width=True):
        try:
            req = api.create_reanalysis_request(
                {
                    "analysis_id": int(analysis_id),
                    "requested_by": st.session_state.user_id,
                    "reason": reanalysis_reason or "Reanalysis requested",
                }
            )
            st.session_state.selected_reanalysis_request_id = req["request_id"]
            st.success(f"Reanalysis request created. ID: {req['request_id']}")
        except Exception as exc:
            show_api_error(exc)

with c3:
    request_id = st.number_input(
        "request_id",
        min_value=1,
        step=1,
        value=int(st.session_state.get("selected_reanalysis_request_id") or 1),
    )
    if st.button("Run reanalysis", use_container_width=True):
        try:
            result = api.run_reanalysis(int(request_id), {"version_memo": "Reanalysis result"})
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.success("Reanalysis completed.")
            st.json(result)
        except Exception as exc:
            show_api_error(exc)

st.divider()
n1, n2 = st.columns(2)
n1.page_link(P.SCR005_MAIN, label="Dashboard", icon=":material/dashboard:")
n2.page_link(P.SCR007_ANALYSIS_HISTORY, label="History", icon=":material/history:")
