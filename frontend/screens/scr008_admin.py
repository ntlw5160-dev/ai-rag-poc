import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import card_grid, hero
from utils import clear_persistent_login_token, clear_user_session, init_session, require_admin, show_api_error

init_session()
require_admin()

hero("관리자 홈", "사용자, 지식화 작업, 분석 작업을 한 곳에서 확인합니다.")

try:
    users = api.list_users()
    pending = len([u for u in users if u.get("status") == "PENDING"])
    jobs = api.list_knowledge_jobs()
    analyses = api.list_analyses()
    c1, c2, c3 = st.columns(3)
    c1.metric("승인 대기 사용자", pending)
    c2.metric("지식화 작업", len(jobs))
    c3.metric("분석 작업", len(analyses))
except Exception as exc:
    show_api_error(exc)

st.divider()
st.subheader("관리 메뉴")
card_grid(
    [
        ("사용자 관리", "가입 승인, 상태 변경, 사용자 정보 수정을 처리합니다."),
        ("지식 관리", "참고문서, 지식 카드, 제안 대응, 전략/리스크 패턴을 관리합니다."),
        ("공공조달 모니터링", "수집 진행률과 Neo4j, GDS, Vector Index 상태를 확인합니다."),
    ]
)

m1, m2, m3 = st.columns(3)
m1.page_link(P.SCR009_USER_MGMT, label="사용자 관리", icon=":material/group:")
m2.page_link(P.SCR011_KNOWLEDGE, label="지식 관리", icon=":material/library_books:")
m3.page_link(P.SCR017_PROCUREMENT_MONITOR, label="공공조달 모니터링", icon=":material/monitoring:")

st.divider()
if st.button("로그아웃"):
    clear_persistent_login_token()
    clear_user_session()
    st.switch_page(P.SCR001_LOGIN)
