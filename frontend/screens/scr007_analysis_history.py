import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from utils import init_session, require_login, show_api_error

init_session()
require_login()

st.title("SCR-007 분석결과 조회")
st.caption("분석 결과 목록과 버전별 결과 요약 조회 · API-ANL-004, API-RSLT-005/006")

col1, col2 = st.columns(2)
with col1:
    project_id = st.number_input("project_id 필터", min_value=0, step=1, value=0)
with col2:
    document_id = st.number_input("document_id 필터", min_value=0, step=1, value=0)

if st.button("분석 이력 조회 · API-ANL-004"):
    params = {}
    if project_id:
        params["project_id"] = int(project_id)
    if document_id:
        params["document_id"] = int(document_id)
    try:
        st.session_state.analyses = api.list_analyses(**params)
    except Exception as exc:
        show_api_error(exc)

analyses = st.session_state.get("analyses", [])
if analyses:
    st.dataframe(analyses, use_container_width=True)
    analysis_id = st.selectbox("analysis_id 선택", [a["analysis_id"] for a in analyses])
    st.session_state.selected_analysis_id = analysis_id

    if st.button("버전 목록 조회 · API-RSLT-005"):
        try:
            st.session_state.analysis_versions = api.list_analysis_versions(int(analysis_id))
        except Exception as exc:
            show_api_error(exc)

versions = st.session_state.get("analysis_versions", [])
if versions:
    st.dataframe(versions, use_container_width=True)
    version_id = st.selectbox("analysis_version_id", [v["analysis_version_id"] for v in versions])
    if st.button("버전 상세 · API-RSLT-006"):
        try:
            detail = api.get_analysis_version(int(version_id))
            st.session_state.selected_analysis_version_id = detail["analysis_version_id"]
            st.json({k: v for k, v in detail.items() if k != "results"})
            for item in detail.get("results", []):
                with st.expander(f"{item['result_type_code']} · {item.get('type_name', '')}"):
                    st.markdown(item["result_html"], unsafe_allow_html=True)
        except Exception as exc:
            show_api_error(exc)

page_link(P.SCR006_ANALYSIS_RESULT, label="SCR-006 분석결과 상세/수정")
