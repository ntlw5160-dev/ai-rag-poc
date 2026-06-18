from __future__ import annotations

from pathlib import Path

import streamlit as st

SITE_ROOT = Path(__file__).resolve().parent
SCREENS_DIR = SITE_ROOT / "screens"


class P:
    """Page paths relative to frontend/app.py (for st.Page and st.page_link)."""

    HOME = "screens/home.py"
    SCR001_LOGIN = "screens/scr001_login.py"
    SCR002_REGISTER = "screens/scr002_register.py"
    SCR003_ACCOUNT_RECOVERY = "screens/scr003_account_recovery.py"
    SCR004_PROFILE = "screens/scr004_profile.py"
    SCR005_MAIN = "screens/scr005_main.py"
    SCR006_ANALYSIS_RESULT = "screens/scr006_analysis_result.py"
    SCR007_ANALYSIS_HISTORY = "screens/scr007_analysis_history.py"
    SCR008_ADMIN = "screens/scr008_admin.py"
    SCR009_USER_MGMT = "screens/scr009_user_management.py"
    SCR010_ADMIN_USER_EDIT = "screens/scr010_admin_user_edit.py"
    SCR011_KNOWLEDGE = "screens/scr011_knowledge.py"
    SCR012_KNOWLEDGE_DETAIL = "screens/scr012_knowledge_detail.py"
    SCR013_SYSTEM = "screens/scr013_system.py"


def page_link(path: str, **kwargs):
    """Navigate to another screen; path is always relative to app.py."""
    return st.page_link(path, **kwargs)


def build_navigation() -> dict[str, list[st.Page]]:
    from utils import is_logged_in

    account_pages = [
        st.Page(P.SCR001_LOGIN, title="SCR-001 로그인", icon="🔐"),
        st.Page(P.SCR002_REGISTER, title="SCR-002 사용자 등록", icon="📝"),
        st.Page(P.SCR003_ACCOUNT_RECOVERY, title="SCR-003 아이디/비밀번호 찾기", icon="❓"),
    ]

    menu: dict[str, list[st.Page]] = {
        "홈": [st.Page(P.HOME, title="홈", icon="📄", default=True)],
        "계정": account_pages,
    }

    if is_logged_in():
        menu["업무"] = [
            st.Page(P.SCR004_PROFILE, title="SCR-004 사용자 정보 수정", icon="👤"),
            st.Page(P.SCR005_MAIN, title="SCR-005 메인", icon="🏠"),
            st.Page(P.SCR006_ANALYSIS_RESULT, title="SCR-006 분석결과", icon="📊"),
            st.Page(P.SCR007_ANALYSIS_HISTORY, title="SCR-007 분석결과 조회", icon="📋"),
        ]

        if st.session_state.get("role") == "ADMIN":
            menu["관리자"] = [
                st.Page(P.SCR008_ADMIN, title="SCR-008 관리자", icon="🛡️"),
                st.Page(P.SCR009_USER_MGMT, title="SCR-009 사용자 관리", icon="👥"),
                st.Page(P.SCR010_ADMIN_USER_EDIT, title="SCR-010 사용자 수정(관리자)", icon="✏️"),
                st.Page(P.SCR011_KNOWLEDGE, title="SCR-011 지식관리", icon="📚"),
                st.Page(P.SCR012_KNOWLEDGE_DETAIL, title="SCR-012 지식화 상세", icon="🔍"),
                st.Page(P.SCR013_SYSTEM, title="SCR-013 시스템 관리", icon="⚙️"),
            ]

    return menu
