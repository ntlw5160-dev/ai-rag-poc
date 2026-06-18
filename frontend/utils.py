import streamlit as st

from api_client import APIError, api


def init_session():
    defaults = {
        "access_token": None,
        "user_id": None,
        "username": None,
        "name": None,
        "email": None,
        "phone": None,
        "role": None,
        "status": None,
        "selected_project_id": None,
        "selected_document_id": None,
        "selected_analysis_id": None,
        "selected_analysis_version_id": None,
        "selected_knowledge_job_id": None,
        "selected_reanalysis_request_id": None,
        "analysis_results": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def is_logged_in() -> bool:
    return bool(st.session_state.get("access_token"))


def require_login():
    init_session()
    if not is_logged_in():
        st.warning("로그인이 필요합니다. **SCR-001 로그인** 페이지로 이동하세요.")
        st.stop()


def require_admin():
    require_login()
    if st.session_state.get("role") != "ADMIN":
        st.error("관리자 권한이 필요합니다.")
        st.stop()


def set_user_session(data: dict):
    st.session_state.access_token = data["access_token"]
    st.session_state.user_id = data["user_id"]
    st.session_state.username = data["username"]
    st.session_state.name = data.get("name")
    st.session_state.email = data.get("email")
    st.session_state.phone = data.get("phone")
    st.session_state.role = data["role"]
    st.session_state.status = data.get("status")


def clear_user_session():
    for key in ["access_token", "user_id", "username", "name", "email", "phone", "role", "status"]:
        st.session_state[key] = None


def show_api_error(exc: Exception):
    if isinstance(exc, APIError):
        st.error(exc.args[0])
    else:
        st.error(str(exc))


def load_dashboard_summary() -> dict:
    docs = api.list_documents()
    analyses = api.list_analyses()
    ref_docs = [d for d in docs if d.get("document_type_code") in ("PROPOSAL", "COMPANY")]
    rfp_docs = [d for d in docs if d.get("document_type_code") == "RFP"]
    completed = [a for a in analyses if a.get("status") == "COMPLETED"]
    pending = [a for a in analyses if a.get("status") in ("PENDING", "IN_PROGRESS")]
    return {
        "rfp_count": len(rfp_docs),
        "ref_count": len(ref_docs),
        "completed_count": len(completed),
        "pending_count": len(pending),
    }
