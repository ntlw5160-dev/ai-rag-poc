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
    SCR014_BID_SEARCH = "screens/scr014_bid_search.py"
    SCR015_BID_RESULT_SEARCH = "screens/scr015_bid_result_search.py"
    SCR019_BID_MAILING = "screens/scr019_bid_mailing.py"
    SCR016_PROCUREMENT_RESULTS = "screens/scr016_procurement_results.py"
    SCR017_PROCUREMENT_MONITOR = "screens/scr017_procurement_monitor.py"
    SCR018_PROCUREMENT_ANALYSIS = "screens/scr018_procurement_analysis.py"


def page_link(path: str, **kwargs):
    """Navigate to another screen; path is always relative to app.py."""
    return st.page_link(path, **kwargs)


def build_navigation() -> dict[str, list[st.Page]]:
    # 업무 페이지는 항상 navigation에 등록해야 로그인 직후 st.switch_page()가 동작합니다.
    menu: dict[str, list[st.Page]] = {
        "": [st.Page(P.HOME, title="Home", default=True)],
        "RFP 분석": [
            st.Page(P.SCR005_MAIN, title="프로젝트·RFP 업로드", icon=":material/dashboard:"),
            st.Page(P.SCR006_ANALYSIS_RESULT, title="RFP 분석 결과", icon=":material/analytics:"),
            st.Page(P.SCR007_ANALYSIS_HISTORY, title="RFP 분석 이력", icon=":material/history:"),
        ],
        "공공조달 관계분석": [
            st.Page(P.SCR018_PROCUREMENT_ANALYSIS, title="질문 기반 분석", icon=":material/psychology:"),
            st.Page(P.SCR016_PROCUREMENT_RESULTS, title="분석 결과·이력", icon=":material/hub:"),
        ],
        "나라장터 조회": [
            st.Page(P.SCR014_BID_SEARCH, title="입찰공고 검색", icon=":material/travel_explore:"),
            st.Page(P.SCR015_BID_RESULT_SEARCH, title="입찰결과 조회", icon=":material/fact_check:"),
            st.Page(P.SCR019_BID_MAILING, title="입찰공고 메일링", icon=":material/mail:"),
        ],
        "계정": [
            st.Page(P.SCR001_LOGIN, title="로그인", icon=":material/login:"),
            st.Page(P.SCR002_REGISTER, title="사용자 등록", icon=":material/person_add:"),
            st.Page(P.SCR003_ACCOUNT_RECOVERY, title="계정 찾기", icon=":material/search:"),
            st.Page(P.SCR004_PROFILE, title="내 정보", icon=":material/account_circle:"),
        ],
    }

    if st.session_state.get("role") == "ADMIN":
        menu["관리자"] = [
            st.Page(P.SCR008_ADMIN, title="관리자 홈", icon=":material/admin_panel_settings:"),
            st.Page(P.SCR009_USER_MGMT, title="사용자 관리", icon=":material/group:"),
            st.Page(P.SCR010_ADMIN_USER_EDIT, title="사용자 수정", icon=":material/edit:"),
            st.Page(P.SCR011_KNOWLEDGE, title="지식 관리", icon=":material/library_books:"),
            st.Page(P.SCR012_KNOWLEDGE_DETAIL, title="지식화 상세", icon=":material/search_insights:"),
            st.Page(P.SCR017_PROCUREMENT_MONITOR, title="공공조달 모니터링", icon=":material/monitoring:"),
        ]

    return menu
