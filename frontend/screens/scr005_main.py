import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import (
    build_document_options,
    init_session,
    load_dashboard_summary,
    load_projects,
    load_rfp_documents,
    require_login,
    show_api_error,
)

init_session()
require_login()

hero("대시보드", "프로젝트 선택, RFP 업로드, qwen3 분석 실행을 한 화면에서 처리합니다.")

try:
    health = api.health()
    if health.get("use_mock_llm"):
        env_file = health.get("env_file", "backend/.env")
        st.error(
            f"현재 **Notebook 2 API**가 Mock 모드(USE_MOCK_LLM=true)입니다.\n\n"
            f"1. Notebook 2에서 `{env_file}` 파일을 열어 `USE_MOCK_LLM=false` 로 수정\n"
            f"2. 또는 Notebook 2에서 `scripts\\notebook2_disable_mock.ps1` 실행\n"
            f"3. **Notebook 2에서 uvicorn API 재시작** (Streamlit 재시작만으로는 안 됩니다)\n"
            f"4. `curl http://10.11.11.12:8000/health` → `\"use_mock_llm\": false` 확인"
        )
    else:
        st.caption(f"qwen3 분석 모드 · 모델: {health.get('ollama_model', 'qwen3:8b')}")
except Exception:
    st.warning("API 헬스체크 실패. Notebook 2 FastAPI(8000) 실행 상태를 확인하세요.")

try:
    summary = load_dashboard_summary()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("RFP 문서", summary["rfp_count"])
    c2.metric("참고 문서", summary["ref_count"])
    c3.metric("분석 완료", summary["completed_count"])
    c4.metric("대기/진행", summary["pending_count"])
except Exception as exc:
    show_api_error(exc)

st.divider()

project_col, upload_col = st.columns([0.95, 1.05], gap="large")

with project_col:
    st.subheader("프로젝트")
    if st.button("프로젝트 목록 새로고침", use_container_width=True):
        try:
            load_projects()
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

    projects = st.session_state.get("projects")
    if projects is None:
        try:
            projects = load_projects()
        except Exception as exc:
            show_api_error(exc)
            projects = []

    if not projects:
        st.caption("문서를 업로드하기 전에 프로젝트를 생성하세요.")
        with st.form("new_project"):
            pname = st.text_input("프로젝트명", value="RFP 분석 PoC")
            pdesc = st.text_input("설명", value="qwen3 기반 RFP 분석")
            if st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True):
                try:
                    p = api.create_project(
                        {"project_name": pname, "description": pdesc, "created_by": st.session_state.user_id}
                    )
                    st.session_state.selected_project_id = p["project_id"]
                    st.session_state.projects = [p]
                    st.success(f"프로젝트가 생성되었습니다. ID: {p['project_id']}")
                    st.rerun()
                except Exception as exc:
                    show_api_error(exc)
    else:
        labels = {f"{p['project_id']} - {p['project_name']}": p["project_id"] for p in projects}
        default_key = next(
            (k for k, pid in labels.items() if pid == st.session_state.get("selected_project_id")),
            list(labels.keys())[0],
        )
        selected = st.selectbox("프로젝트 선택", list(labels.keys()), index=list(labels.keys()).index(default_key))
        st.session_state.selected_project_id = labels[selected]

        with st.expander("새 프로젝트 생성"):
            with st.form("new_project"):
                pname = st.text_input("프로젝트명", placeholder="예: 교육청 네트워크 사업")
                pdesc = st.text_input("설명", placeholder="프로젝트 설명")
                if st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True):
                    if not pname.strip():
                        st.error("프로젝트명을 입력하세요.")
                    else:
                        try:
                            p = api.create_project(
                                {
                                    "project_name": pname.strip(),
                                    "description": pdesc.strip() or None,
                                    "created_by": st.session_state.user_id,
                                }
                            )
                            st.session_state.selected_project_id = p["project_id"]
                            load_projects()
                            st.success(f"프로젝트가 생성되었습니다: {p['project_name']}")
                            st.rerun()
                        except Exception as exc:
                            show_api_error(exc)

with upload_col:
    st.subheader("RFP PDF 업로드")
    project_id = st.session_state.get("selected_project_id")
    if not project_id:
        st.warning("먼저 프로젝트를 생성하거나 선택하세요.")
    uploaded = st.file_uploader("PDF 파일", type=["pdf"])
    title = st.text_input("문서 제목", value=uploaded.name if uploaded else "")
    can_upload = bool(project_id and uploaded)
    if st.button("업로드", type="primary", use_container_width=True, disabled=not can_upload):
        try:
            result = api.upload_document(
                {
                    "project_id": str(project_id),
                    "document_type_code": "RFP",
                    "title": title or uploaded.name,
                    "uploader_id": str(st.session_state.user_id),
                },
                uploaded.name,
                uploaded.getvalue(),
            )
            st.session_state.selected_document_id = result["document_id"]
            st.success(result["message"])
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

st.divider()

st.subheader("qwen3 분석 실행")
analysis_col, action_col = st.columns([0.8, 1.2], gap="large")

project_id = st.session_state.get("selected_project_id")
rfp_docs: list[dict] = []
if project_id:
    try:
        rfp_docs = load_rfp_documents(project_id)
    except Exception as exc:
        show_api_error(exc)

with analysis_col:
    if not project_id:
        st.info("프로젝트를 먼저 선택하세요.")
        doc_id = None
    elif not rfp_docs:
        st.info("분석할 RFP PDF를 먼저 업로드하세요.")
        doc_id = None
    else:
        doc_options = build_document_options(rfp_docs)
        doc_labels = {label: doc_id for label, doc_id in doc_options}
        default_label = next(
            (label for label, did in doc_options if did == st.session_state.get("selected_document_id")),
            doc_options[0][0],
        )
        selected_label = st.selectbox(
            "RFP PDF 파일",
            list(doc_labels.keys()),
            index=list(doc_labels.keys()).index(default_label),
        )
        doc_id = doc_labels[selected_label]
        st.session_state.selected_document_id = doc_id
    memo = st.text_input("분석 메모", placeholder="분석 시 참고할 내용을 입력하세요")

with action_col:
    st.caption("노트북 2 FastAPI가 PDF 텍스트를 추출한 뒤 Ollama qwen3:8b로 항목별 분석을 수행합니다.")
    mock_mode = False
    try:
        mock_mode = bool(api.health().get("use_mock_llm"))
    except Exception:
        pass
    a1, a2, a3 = st.columns(3)
    with a1:
        if st.button(
            "\uBD84\uC11D \uC2E4\uD589",
            type="primary",
            use_container_width=True,
            disabled=not doc_id or mock_mode,
        ):
            try:
                result = api.run_analysis(int(doc_id), st.session_state.user_id, memo or None)
                st.session_state.selected_analysis_id = result["analysis_id"]
                st.session_state.selected_analysis_version_id = result.get("analysis_version_id")
                st.session_state.selected_document_id = doc_id
                st.session_state.results_context_key = None
                st.success(f"\uBD84\uC11D \uC791\uC5C5\uC744 \uC2DC\uC791\uD588\uC2B5\uB2C8\uB2E4. \uC791\uC5C5 ID: {result['analysis_id']}")
                st.caption("\uC0C1\uD0DC \uC870\uD68C\uB97C \uB20C\uB7EC \uC9C4\uD589 \uC0C1\uD669\uC744 \uD655\uC778\uD558\uC138\uC694.")
            except Exception as exc:
                show_api_error(exc)
    with a2:
        if st.button("\uC0C1\uD0DC \uC870\uD68C", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id")
            if not aid:
                st.warning("\uBA3C\uC800 \uBD84\uC11D\uC744 \uC2E4\uD589\uD558\uC138\uC694.")
            else:
                try:
                    status_result = api.get_analysis_status(int(aid))
                    if status_result.get("analysis_version_id"):
                        st.session_state.selected_analysis_version_id = status_result["analysis_version_id"]
                    status_text = status_result.get("status")
                    message = status_result.get("message", "")
                    elapsed = status_result.get("elapsed_seconds")
                    version_id = status_result.get("analysis_version_id")
                    if status_text == "COMPLETED":
                        st.success(message or "\uBD84\uC11D\uC774 \uC644\uB8CC\uB418\uC5C8\uC2B5\uB2C8\uB2E4.")
                        if version_id:
                            st.caption(f"\uACB0\uACFC \uBC84\uC804 ID: {version_id}")
                    elif status_text == "FAILED":
                        st.error("??? ??????.")
                        if message:
                            st.caption(message)
                    elif status_text == "CANCELLED":
                        st.warning(message or "\uBD84\uC11D\uC774 \uC911\uB2E8\uB418\uC5C8\uC2B5\uB2C8\uB2E4.")
                    else:
                        st.info(message or f"\uBD84\uC11D \uC9C4\uD589 \uC911\uC785\uB2C8\uB2E4. \uACBD\uACFC \uC2DC\uAC04: {elapsed or 0}\uCD08")
                    with st.expander("?? ?? ??"):
                        st.write(f"?? ID: {status_result.get('analysis_id')}")
                        st.write(f"??: {status_text}")
                        st.write(f"?? ??: {elapsed or 0}?")
                        if status_result.get("error_message"):
                            st.write(f"?? ??: {status_result.get('error_message')}")
                except Exception as exc:
                    show_api_error(exc)
    with a3:
        if st.button("\uBD84\uC11D \uC911\uB2E8", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id")
            if aid:
                try:
                    cancel_result = api.cancel_analysis(int(aid))
                    st.warning(cancel_result.get("message", "\uBD84\uC11D\uC744 \uC911\uB2E8\uD588\uC2B5\uB2C8\uB2E4."))
                    with st.expander("\uC0C1\uC138 \uC0C1\uD0DC \uBCF4\uAE30"):
                        st.json(cancel_result)
                except Exception as exc:
                    show_api_error(exc)
            else:
                st.warning("\uC120\uD0DD\uB41C \uBD84\uC11D \uC791\uC5C5\uC774 \uC5C6\uC2B5\uB2C8\uB2E4.")

st.divider()
st.subheader("빠른 이동")
l1, l2, l3 = st.columns(3)
l1.page_link(P.SCR006_ANALYSIS_RESULT, label="분석 결과", icon=":material/analytics:")
l2.page_link(P.SCR007_ANALYSIS_HISTORY, label="분석 이력", icon=":material/history:")
if st.session_state.role == "ADMIN":
    l3.page_link(P.SCR008_ADMIN, label="관리자 홈", icon=":material/admin_panel_settings:")
else:
    l3.write("")
