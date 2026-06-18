import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from utils import init_session, set_user_session, show_api_error

init_session()

st.title("SCR-001 로그인")
st.caption("등록된 사용자가 시스템에 접속합니다.")

with st.form("login_form"):
    username = st.text_input("아이디", placeholder="아이디 입력")
    password = st.text_input("비밀번호", type="password")
    remember = st.checkbox("아이디 저장")
    submitted = st.form_submit_button("로그인", type="primary", use_container_width=True)

if submitted:
    try:
        data = api.login(username, password)
        set_user_session(data)
        if remember:
            st.session_state.saved_username = username
        st.success(data["message"])
        st.info("SCR-005 메인 페이지로 이동하세요.")
    except Exception as exc:
        show_api_error(exc)

st.divider()
col1, col2 = st.columns(2)
with col1:
    page_link(P.SCR002_REGISTER, label="사용자 등록", icon="📝")
with col2:
    page_link(P.SCR003_ACCOUNT_RECOVERY, label="아이디/비밀번호 찾기", icon="❓")
