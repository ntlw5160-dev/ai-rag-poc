import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from utils import build_document_options, init_session, load_projects, load_rfp_documents, require_login, show_api_error

init_session()
require_login()

st.title("분석결과 조회")
st.caption("프로젝트와 RFP 문서를 선택해 분석 이력과 버전별 결과를 조회합니다.")

try:
    projects = st.session_state.get("projects") or load_projects()
except Exception as exc:
    show_api_error(exc)
    projects = []

if not projects:
    st.info("조회할 프로젝트가 없습니다.")
    st.stop()

project_labels = {
    f"{project['project_name']} (#{project['project_id']})": project["project_id"]
    for project in projects
}
default_project_label = next(
    (
        label
        for label, selected_id in project_labels.items()
        if selected_id == st.session_state.get("selected_project_id")
    ),
    next(iter(project_labels)),
)

project_col, document_col = st.columns(2)
with project_col:
    selected_project_label = st.selectbox(
        "프로젝트명",
        list(project_labels),
        index=list(project_labels).index(default_project_label),
    )
project_id = project_labels[selected_project_label]
st.session_state.selected_project_id = project_id

try:
    documents = load_rfp_documents(project_id)
except Exception as exc:
    show_api_error(exc)
    documents = []

if not documents:
    st.info("선택한 프로젝트에 RFP 문서가 없습니다.")
    st.stop()

document_options = build_document_options(documents)
document_labels = {label: selected_id for label, selected_id in document_options}
default_document_label = next(
    (
        label
        for label, selected_id in document_options
        if selected_id == st.session_state.get("selected_document_id")
    ),
    document_options[0][0],
)
with document_col:
    selected_document_label = st.selectbox(
        "RFP 문서명",
        list(document_labels),
        index=list(document_labels).index(default_document_label),
    )
document_id = document_labels[selected_document_label]
st.session_state.selected_document_id = document_id

context_key = f"{project_id}:{document_id}"
if st.session_state.get("analysis_history_context_key") != context_key:
    st.session_state.analysis_history_context_key = context_key
    st.session_state.analyses = []
    st.session_state.analysis_versions = []

if st.button("분석 이력 조회", type="primary"):
    try:
        st.session_state.analyses = api.list_analyses(
            project_id=project_id,
            document_id=document_id,
        )
    except Exception as exc:
        show_api_error(exc)

analyses = st.session_state.get("analyses", [])
if analyses:
    st.dataframe(analyses, use_container_width=True, hide_index=True)
    analysis_id = st.selectbox("분석 작업", [analysis["analysis_id"] for analysis in analyses])
    st.session_state.selected_analysis_id = analysis_id

    if st.button("버전 목록 조회"):
        try:
            st.session_state.analysis_versions = api.list_analysis_versions(int(analysis_id))
        except Exception as exc:
            show_api_error(exc)
elif st.session_state.get("analysis_history_context_key") == context_key:
    st.caption("선택한 문서의 분석 이력을 조회하세요.")

versions = st.session_state.get("analysis_versions", [])
if versions:
    st.dataframe(versions, use_container_width=True, hide_index=True)
    version_id = st.selectbox("분석 버전", [version["analysis_version_id"] for version in versions])
    if st.button("버전 상세 조회"):
        try:
            detail = api.get_analysis_version(int(version_id))
            st.session_state.selected_analysis_version_id = detail["analysis_version_id"]
            st.json({key: value for key, value in detail.items() if key != "results"})
            for item in detail.get("results", []):
                with st.expander(f"{item['result_type_code']} · {item.get('type_name', '')}"):
                    st.markdown(item["result_html"], unsafe_allow_html=True)
        except Exception as exc:
            show_api_error(exc)

page_link(P.SCR006_ANALYSIS_RESULT, label="분석결과 상세/수정")