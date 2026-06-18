import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from utils import clear_user_session, init_session, require_admin, show_api_error

init_session()
require_admin()

st.title("SCR-008 관리자 페이지")
st.caption("사용자 관리 · 지식관리 · 시스템 관리 이동 및 요약 현황")

try:
    users = api.list_users()
    pending = len([u for u in users if u.get("status") == "PENDING"])
    jobs = api.list_knowledge_jobs()
    analyses = api.list_analyses()
    c1, c2, c3 = st.columns(3)
    c1.metric("대기 중 사용자", pending)
    c2.metric("지식화 작업", len(jobs))
    c3.metric("분석 작업", len(analyses))
except Exception as exc:
    show_api_error(exc)

st.divider()
st.subheader("관리 메뉴")
m1, m2, m3 = st.columns(3)
m1.page_link(P.SCR009_USER_MGMT, label="SCR-009 사용자 관리", icon="👥")
m2.page_link(P.SCR011_KNOWLEDGE, label="SCR-011 지식관리", icon="📚")
m3.page_link(P.SCR013_SYSTEM, label="SCR-013 시스템 관리", icon="⚙️")

st.divider()
if st.button("로그아웃"):
    clear_user_session()
    st.rerun()
