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
        st.Page(P.SCR001_LOGIN, title="Sign in", icon=":material/login:"),
        st.Page(P.SCR002_REGISTER, title="Register", icon=":material/person_add:"),
        st.Page(P.SCR003_ACCOUNT_RECOVERY, title="Account recovery", icon=":material/search:"),
    ]

    menu: dict[str, list[st.Page]] = {
        "Overview": [st.Page(P.HOME, title="Home", icon=":material/space_dashboard:", default=True)],
        "Account": account_pages,
    }

    if is_logged_in():
        menu["Workspace"] = [
            st.Page(P.SCR005_MAIN, title="Dashboard", icon=":material/dashboard:"),
            st.Page(P.SCR006_ANALYSIS_RESULT, title="Analysis results", icon=":material/analytics:"),
            st.Page(P.SCR007_ANALYSIS_HISTORY, title="History", icon=":material/history:"),
            st.Page(P.SCR004_PROFILE, title="Profile", icon=":material/account_circle:"),
        ]

        if st.session_state.get("role") == "ADMIN":
            menu["Admin"] = [
                st.Page(P.SCR008_ADMIN, title="Admin home", icon=":material/admin_panel_settings:"),
                st.Page(P.SCR009_USER_MGMT, title="Users", icon=":material/group:"),
                st.Page(P.SCR010_ADMIN_USER_EDIT, title="Edit user", icon=":material/edit:"),
                st.Page(P.SCR011_KNOWLEDGE, title="Knowledge", icon=":material/library_books:"),
                st.Page(P.SCR012_KNOWLEDGE_DETAIL, title="Knowledge detail", icon=":material/search_insights:"),
                st.Page(P.SCR013_SYSTEM, title="System", icon=":material/settings:"),
            ]

    return menu
