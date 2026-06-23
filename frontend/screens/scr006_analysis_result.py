import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from constants import RESULT_TYPE_LABELS
from navigation import P
from ui import hero
from utils import (
    build_document_options,
    init_session,
    load_projects,
    load_rfp_documents,
    require_login,
    show_api_error,
    sync_analysis_results,
    strip_legacy_analysis_html,
)

init_session()
require_login()

hero("분석 결과", "qwen3가 생성한 항목별 분석 결과를 확인하고 새 버전으로 저장합니다.")

projects = st.session_state.get("projects")
if projects is None:
    try:
        projects = load_projects()
    except Exception as exc:
        show_api_error(exc)
        projects = []

if not projects:
    st.warning("프로젝트가 없습니다. 대시보드에서 프로젝트를 먼저 생성하세요.")
    st.page_link(P.SCR005_MAIN, label="대시보드로 이동", icon=":material/dashboard:")
    st.stop()

project_labels = {p["project_name"]: p["project_id"] for p in projects}
default_project_name = next(
    (p["project_name"] for p in projects if p["project_id"] == st.session_state.get("selected_project_id")),
    list(project_labels.keys())[0],
)

select_col, load_col = st.columns([1, 1], gap="large")
with select_col:
    selected_project_name = st.selectbox(
        "프로젝트",
        list(project_labels.keys()),
        index=list(project_labels.keys()).index(default_project_name),
    )
    project_id = project_labels[selected_project_name]
    st.session_state.selected_project_id = project_id

    try:
        rfp_docs = load_rfp_documents(project_id)
    except Exception as exc:
        show_api_error(exc)
        st.stop()
    if not rfp_docs:
        st.info("선택한 프로젝트에 업로드된 RFP PDF가 없습니다.")
        st.stop()

    doc_options = build_document_options(rfp_docs)
    doc_labels = {label: doc_id for label, doc_id in doc_options}
    default_doc_label = next(
        (label for label, did in doc_options if did == st.session_state.get("selected_document_id")),
        doc_options[0][0],
    )
    selected_doc_label = st.selectbox(
        "RFP PDF 파일",
        list(doc_labels.keys()),
        index=list(doc_labels.keys()).index(default_doc_label),
    )
    document_id = doc_labels[selected_doc_label]
    selected_doc_name = selected_doc_label
    st.session_state.selected_document_id = document_id

with load_col:
    st.caption("프로젝트 또는 RFP 파일을 바꾸면 해당 파일의 최신 분석 결과를 자동으로 불러옵니다.")
    if st.button("결과 새로고침", type="primary", use_container_width=True):
        st.session_state.results_context_key = None
        st.rerun()

try:
    loaded = sync_analysis_results(project_id, document_id)
except Exception as exc:
    show_api_error(exc)
    loaded = False

analysis_id = st.session_state.get("selected_analysis_id")
version_id = st.session_state.get("selected_analysis_version_id")
version_no = st.session_state.get("selected_version_no")
if loaded and version_id:
    st.caption(
        f"프로젝트: {selected_project_name} · 파일: {selected_doc_name} · "
        f"버전 {version_no} (ID: {version_id})"
    )
elif not loaded:
    st.warning("선택한 파일에 대한 완료된 분석 결과가 없습니다. 대시보드에서 분석을 먼저 실행하세요.")

data = st.session_state.get("analysis_results")
if not data:
    st.stop()

ordered_codes = ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]
results_by_code = {item["result_type_code"]: item for item in data["results"]}
st.caption("사업 개요 → 요구사항 → 작성 전략 → 제출 준비 → 평가 전략 → 계약·리스크 순서로 검토하세요.")
tabs = st.tabs([RESULT_TYPE_LABELS[code] for code in ordered_codes if code in results_by_code])
edit_htmls: dict[str, str] = {}

for tab, code in zip(tabs, [code for code in ordered_codes if code in results_by_code]):
    item = results_by_code[code]
    display_html = strip_legacy_analysis_html(item["result_html"])
    with tab:
        st.markdown(display_html, unsafe_allow_html=True)
        edit_htmls[code] = display_html

st.divider()
st.subheader("저장 및 재분석")
version_memo = st.text_input("버전 메모", value="사용자 수정")
change_reason = st.text_input("변경 사유", value="내용 보완")

if not analysis_id:
    st.warning("분석 ID를 찾을 수 없습니다. 결과를 다시 불러오세요.")
    st.stop()

c1, c2, c3 = st.columns(3)
with c1:
    if st.button("수정본 저장", type="primary", use_container_width=True):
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
            st.session_state.results_context_key = None
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.session_state.analysis_results = api.get_analysis_results(result["analysis_version_id"])
            st.success(result["message"])
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

with c2:
    reanalysis_reason = st.text_area("재분석 의견", key="reanalysis_reason", height=90)
    if st.button("재분석 실행", type="primary", use_container_width=True):
        try:
            req = api.create_reanalysis_request(
                {
                    "analysis_id": int(analysis_id),
                    "requested_by": st.session_state.user_id,
                    "reason": reanalysis_reason or "재분석 요청",
                }
            )
            st.session_state.selected_reanalysis_request_id = req["request_id"]
            st.session_state.reanalysis_status = {"status": req.get("status", "PENDING"), "elapsed_seconds": 0}
            st.success("재분석을 시작했습니다. 진행 상황을 조회할 수 있습니다.")
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

with c3:
    request_id = st.session_state.get("selected_reanalysis_request_id")
    stored_progress = st.session_state.get("reanalysis_status")
    if request_id and (not stored_progress or stored_progress.get("status") in {"PENDING", "IN_PROGRESS"}):
        try:
            progress = api.get_reanalysis_status(int(request_id))
            st.session_state.reanalysis_status = progress
            if progress.get("status") == "COMPLETED" and progress.get("analysis_version_id"):
                version_id = progress["analysis_version_id"]
                st.session_state.results_context_key = None
                st.session_state.selected_analysis_version_id = version_id
                st.session_state.analysis_results = api.get_analysis_results(version_id)
                st.rerun()
        except Exception:
            pass
    if request_id and st.button("진행 상황 조회", use_container_width=True):
        try:
            progress = api.get_reanalysis_status(int(request_id))
            st.session_state.reanalysis_status = progress
            if progress["status"] == "COMPLETED" and progress.get("analysis_version_id"):
                st.session_state.results_context_key = None
                st.session_state.selected_analysis_version_id = progress["analysis_version_id"]
                st.session_state.analysis_results = api.get_analysis_results(progress["analysis_version_id"])
        except Exception as exc:
            show_api_error(exc)

    progress = st.session_state.get("reanalysis_status")
    if not request_id:
        st.caption("재분석 의견을 입력한 뒤 실행하세요.")
    elif progress:
        labels = {
            "PENDING": "재분석 대기 중",
            "IN_PROGRESS": "재분석 진행 중",
            "COMPLETED": "재분석 완료",
            "FAILED": "재분석 실패",
            "CANCELLED": "재분석 중단",
        }
        message = f"{labels.get(progress['status'], progress['status'])} · 경과 {progress.get('elapsed_seconds') or 0}초"
        if progress["status"] == "COMPLETED":
            st.success(message)
        elif progress["status"] == "FAILED":
            st.error(progress.get("error_message") or message)
        else:
            st.info(message)

        if progress["status"] in {"PENDING", "IN_PROGRESS"}:
            time.sleep(3)
            st.rerun()

st.divider()
n1, n2 = st.columns(2)
n1.page_link(P.SCR005_MAIN, label="대시보드", icon=":material/dashboard:")
n2.page_link(P.SCR007_ANALYSIS_HISTORY, label="분석 이력", icon=":material/history:")
