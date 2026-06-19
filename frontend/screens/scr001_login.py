import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from ui import hero
from utils import init_session, is_logged_in, set_user_session, show_api_error

init_session()

if is_logged_in():
    st.switch_page(P.SCR005_MAIN)

hero("로그인", "RFP 분석 업무 공간에 접속합니다.")

left, right = st.columns([1.1, 0.9], gap="large")

with left:
    with st.form("login_form"):
        username = st.text_input("아이디", placeholder="아이디 입력")
        password = st.text_input("비밀번호", type="password", placeholder="비밀번호 입력")
        remember = st.checkbox("아이디 저장")
        submitted = st.form_submit_button("로그인", type="primary", use_container_width=True)

    if submitted:
        if not username.strip() or not password:
            st.error("아이디와 비밀번호를 입력하세요.")
        else:
            try:
                data = api.login(username.strip(), password)
                set_user_session(data)
                if remember:
                    st.session_state.saved_username = username.strip()
                st.switch_page(P.SCR005_MAIN)
            except Exception as exc:
                show_api_error(exc)

with right:
    st.markdown("### 처음 사용하시나요?")
    st.caption("사용자 등록 후 관리자 정책에 따라 시스템을 이용할 수 있습니다.")
    page_link(P.SCR002_REGISTER, label="사용자 등록", icon=":material/person_add:")
    page_link(P.SCR003_ACCOUNT_RECOVERY, label="아이디/비밀번호 찾기", icon=":material/search:")
