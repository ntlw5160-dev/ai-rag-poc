import streamlit as st

from api_client import APIError, api


def init_session():
    defaults = {
        "access_token": None,
        "user_id": None,
        "username": None,
        "role": None,
        "selected_project_id": None,
        "selected_document_id": None,
        "selected_analysis_id": None,
        "selected_analysis_version_id": None,
        "selected_reanalysis_request_id": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def is_logged_in() -> bool:
    return bool(st.session_state.get("access_token"))


def require_login():
    init_session()
    if not is_logged_in():
        st.warning("로그인이 필요합니다. SCR-001 로그인 페이지로 이동하세요.")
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
    st.session_state.role = data["role"]


def clear_user_session():
    st.session_state.access_token = None
    st.session_state.user_id = None
    st.session_state.username = None
    st.session_state.role = None


def show_api_error(exc: Exception):
    if isinstance(exc, APIError):
        st.error(exc.args[0])
    else:
        st.error(str(exc))
