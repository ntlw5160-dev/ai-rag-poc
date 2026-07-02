import time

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

dashboard_notice = st.session_state.pop("dashboard_notice", None)
if dashboard_notice:
    st.success(dashboard_notice)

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


def _normalize_project_name(name: str | None) -> str:
    return " ".join((name or "").split()).strip()


def _project_name_exists(projects: list[dict], name: str, exclude_project_id: int | None = None) -> bool:
    normalized = _normalize_project_name(name)
    return any(
        _normalize_project_name(project.get("project_name")) == normalized
        and project.get("project_id") != exclude_project_id
        for project in projects
    )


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
        with st.form("new_project_empty"):
            pname = st.text_input("프로젝트명", value="RFP 분석 PoC")
            pdesc = st.text_input("설명", value="qwen3 기반 RFP 분석")
            if st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True):
                pname = _normalize_project_name(pname)
                if not pname:
                    st.error("프로젝트명을 입력하세요.")
                else:
                    try:
                        p = api.create_project(
                            {"project_name": pname, "description": pdesc.strip() or None, "created_by": st.session_state.user_id}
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
        selected_project = next(
            (project for project in projects if project["project_id"] == st.session_state.selected_project_id),
            projects[0],
        )

        with st.expander("새 프로젝트 생성"):
            with st.form("new_project"):
                pname = st.text_input("프로젝트명", placeholder="예: 교육청 네트워크 사업")
                pdesc = st.text_input("설명", placeholder="프로젝트 설명")
                if st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True):
                    pname = _normalize_project_name(pname)
                    if not pname:
                        st.error("프로젝트명을 입력하세요.")
                    elif _project_name_exists(projects, pname):
                        st.error("이미 같은 프로젝트명이 있습니다.")
                    else:
                        try:
                            p = api.create_project(
                                {
                                    "project_name": pname,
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

        with st.expander("선택 프로젝트 수정/삭제"):
            with st.form("edit_project"):
                edit_name = st.text_input("프로젝트명 수정", value=selected_project.get("project_name") or "")
                edit_desc = st.text_input("설명 수정", value=selected_project.get("description") or "")
                if st.form_submit_button("프로젝트 수정", type="primary", use_container_width=True):
                    edit_name = _normalize_project_name(edit_name)
                    if not edit_name:
                        st.error("프로젝트명을 입력하세요.")
                    elif _project_name_exists(projects, edit_name, exclude_project_id=selected_project["project_id"]):
                        st.error("이미 같은 프로젝트명이 있습니다.")
                    else:
                        try:
                            api.update_project(
                                selected_project["project_id"],
                                {"project_name": edit_name, "description": edit_desc.strip() or None},
                            )
                            load_projects()
                            st.success("프로젝트가 수정되었습니다.")
                            st.rerun()
                        except Exception as exc:
                            show_api_error(exc)

            @st.dialog("프로젝트 삭제 확인")
            def _confirm_delete_project(project_id: int, project_name: str, document_count: int):
                st.warning(
                    f"프로젝트 내에 문서가 있습니다. 삭제 하겠습니까?\n\n"
                    f"프로젝트: {project_name}\n문서 수: {document_count}개"
                )
                c_yes, c_no = st.columns(2)
                with c_yes:
                    if st.button("네", type="primary", use_container_width=True):
                        try:
                            api.delete_project(project_id, force=True)
                            st.session_state.selected_project_id = None
                            st.session_state.selected_document_id = None
                            st.session_state.selected_analysis_id = None
                            st.session_state.selected_analysis_version_id = None
                            st.session_state.projects = None
                            load_projects()
                            st.success("프로젝트와 등록 문서가 삭제되었습니다.")
                            st.rerun()
                        except Exception as exc:
                            show_api_error(exc)
                with c_no:
                    if st.button("아니오", use_container_width=True):
                        st.info("삭제를 취소했습니다.")
                        st.rerun()

            st.info("문서가 등록된 프로젝트도 확인 팝업에서 '네'를 선택하면 삭제할 수 있습니다.")
            delete_confirm = st.checkbox("선택한 프로젝트를 삭제합니다.", key=f"delete_project_confirm_{selected_project['project_id']}")
            if st.button("프로젝트 삭제", use_container_width=True, disabled=not delete_confirm):
                try:
                    project_documents = api.list_documents(project_id=selected_project["project_id"])
                    if project_documents:
                        _confirm_delete_project(
                            int(selected_project["project_id"]),
                            selected_project.get("project_name") or "",
                            len(project_documents),
                        )
                    else:
                        api.delete_project(selected_project["project_id"])
                        st.session_state.selected_project_id = None
                        st.session_state.selected_document_id = None
                        st.session_state.selected_analysis_id = None
                        st.session_state.selected_analysis_version_id = None
                        st.session_state.projects = None
                        load_projects()
                        st.success("프로젝트가 삭제되었습니다.")
                        st.rerun()
                except Exception as exc:
                    show_api_error(exc)
with upload_col:
    st.subheader("RFP 문서 업로드")
    project_id = st.session_state.get("selected_project_id")
    if not project_id:
        st.warning("먼저 프로젝트를 생성하거나 선택하세요.")
    uploaded = st.file_uploader("파일", type=None)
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
    st.caption("Notebook 2 FastAPI가 PDF 본문을 추출한 뒤 Ollama로 분석합니다.")
    mock_mode = False
    try:
        mock_mode = bool(api.health().get("use_mock_llm"))
    except Exception:
        pass

    active_analysis_id = st.session_state.get("selected_analysis_id")
    stored_progress = st.session_state.get("analysis_status")
    if active_analysis_id and stored_progress and stored_progress.get("status") in {"PENDING", "IN_PROGRESS"}:
        try:
            progress = api.get_analysis_status(int(active_analysis_id))
            st.session_state.analysis_status = progress
            if progress.get("analysis_version_id"):
                st.session_state.selected_analysis_version_id = progress["analysis_version_id"]
        except Exception:
            pass

    a1, a2, a3 = st.columns(3)
    with a1:
        if st.button(
            "분석 실행",
            type="primary",
            use_container_width=True,
            disabled=not doc_id or mock_mode,
        ):
            try:
                result = api.run_analysis(int(doc_id), st.session_state.user_id, memo or None)
                st.session_state.selected_analysis_id = result["analysis_id"]
                st.session_state.selected_analysis_version_id = result.get("analysis_version_id")
                st.session_state.selected_document_id = doc_id
                st.session_state.selected_analysis_document_id = doc_id
                st.session_state.selected_analysis_project_id = project_id
                st.session_state.results_context_key = None
                st.session_state.analysis_auto_open_pending = True
                st.session_state.analysis_status = {
                    "status": result.get("status", "PENDING"),
                    "elapsed_seconds": 0,
                    "analysis_id": result["analysis_id"],
                    "analysis_version_id": result.get("analysis_version_id"),
                }
                st.rerun()
            except Exception as exc:
                show_api_error(exc)

    with a2:
        if st.button("진행 상황 조회", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id")
            if not aid:
                st.warning("먼저 분석을 실행하세요.")
            else:
                try:
                    progress = api.get_analysis_status(int(aid))
                    st.session_state.analysis_status = progress
                    if progress.get("analysis_version_id"):
                        st.session_state.selected_analysis_version_id = progress["analysis_version_id"]
                except Exception as exc:
                    show_api_error(exc)

    with a3:
        if st.button("분석 중단", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id")
            if not aid:
                st.warning("선택된 분석 작업이 없습니다.")
            else:
                try:
                    st.session_state.analysis_status = api.cancel_analysis(int(aid))
                    st.session_state.analysis_auto_open_pending = False
                except Exception as exc:
                    show_api_error(exc)

    progress = st.session_state.get("analysis_status")
    if progress:
        labels = {
            "PENDING": "분석 대기 중",
            "IN_PROGRESS": "분석 진행 중",
            "COMPLETED": "분석 완료",
            "FAILED": "분석 실패",
            "CANCELLED": "분석 중단",
        }
        status_text = progress.get("status", "PENDING")
        message = f"{labels.get(status_text, status_text)} · 경과 {progress.get('elapsed_seconds') or 0}초"
        if status_text == "COMPLETED":
            version_id = progress.get("analysis_version_id")
            if version_id:
                st.session_state.selected_analysis_version_id = version_id
                st.session_state.selected_analysis_document_id = doc_id
                st.session_state.selected_analysis_project_id = project_id
                st.session_state.results_context_key = None
            st.success(message)
            if version_id and st.session_state.get("analysis_auto_open_pending"):
                st.session_state.analysis_auto_open_pending = False
                st.switch_page(P.SCR006_ANALYSIS_RESULT)
        elif status_text == "FAILED":
            st.session_state.analysis_auto_open_pending = False
            st.error(progress.get("error_message") or progress.get("message") or message)
        elif status_text == "CANCELLED":
            st.session_state.analysis_auto_open_pending = False
            st.warning(message)
        else:
            st.info(message)

        if status_text in {"PENDING", "IN_PROGRESS"}:
            time.sleep(3)
            st.rerun()

st.divider()
st.markdown(
    """
<div class="quick-nav-header">
  <div>
    <h3>빠른 이동</h3>
    <p>자주 쓰는 화면으로 바로 이동하세요.</p>
  </div>
</div>
    """,
    unsafe_allow_html=True,
)

quick_links = [
    {
        "title": "분석 결과",
        "description": "프로젝트와 RFP 문서를 선택해 저장된 결과를 조회합니다.",
        "icon": "🧭",
        "page": P.SCR006_ANALYSIS_RESULT,
        "button": "분석 결과",
        "key": "quick_nav_result",
    },
    {
        "title": "분석 이력",
        "description": "분석 버전, 재분석 기록, 변경 이력을 추적합니다.",
        "icon": "🕘",
        "page": P.SCR007_ANALYSIS_HISTORY,
        "button": "분석 이력",
        "key": "quick_nav_history",
    },
]
if st.session_state.role == "ADMIN":
    quick_links.append(
        {
            "title": "관리자 홈",
            "description": "사용자, 시스템, 지식 관리 메뉴로 이동합니다.",
            "icon": "⚙️",
            "page": P.SCR008_ADMIN,
            "button": "관리자 홈",
            "key": "quick_nav_admin",
        }
    )

cols = st.columns(len(quick_links), gap="large")
for col, item in zip(cols, quick_links):
    with col:
        st.markdown(
            f"""
<div class="quick-nav-card">
  <div class="quick-nav-icon">{item["icon"]}</div>
  <strong>{item["title"]}</strong>
  <span>{item["description"]}</span>
</div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown('<div class="quick-nav-action">', unsafe_allow_html=True)
        if st.button(item["button"], key=item["key"], use_container_width=True):
            st.switch_page(item["page"])
        st.markdown("</div>", unsafe_allow_html=True)
