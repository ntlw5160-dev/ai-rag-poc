import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from config import API_BASE_URL
from navigation import P, page_link
from utils import init_session, show_api_error

init_session()

st.title("SCR-002 사용자 등록")
st.caption("신규 사용자가 계정 등록을 신청합니다. · POST /users/register")

with st.expander("API 연결 확인", expanded=False):
    st.code(f"API_BASE_URL = {API_BASE_URL}", language="text")
    st.caption("등록 요청 URL: POST {}/users/register".format(API_BASE_URL.rstrip("/")))
    if st.button("API 헬스체크"):
        try:
            st.success(api.health())
        except Exception as exc:
            show_api_error(exc)

with st.form("register_form"):
    username = st.text_input("아이디")
    password = st.text_input("비밀번호", type="password")
    password2 = st.text_input("비밀번호 재입력", type="password")
    name = st.text_input("사용자 이름")
    phone = st.text_input("전화번호")
    email = st.text_input("이메일", placeholder="user@example.com")
    submitted = st.form_submit_button("등록", type="primary", use_container_width=True)

if submitted:
    if not username or not password or not name or not email:
        st.error("아이디, 비밀번호, 이름, 이메일은 필수입니다.")
    elif password != password2:
        st.error("비밀번호와 재입력 값이 일치하지 않습니다.")
    else:
        try:
            result = api.register(
                {
                    "username": username.strip(),
                    "password": password,
                    "name": name.strip(),
                    "email": email.strip(),
                    "phone": phone.strip() or None,
                }
            )
            st.success(result["message"])
            st.write(f"user_id: {result['user_id']}, status: {result['status']}")
        except Exception as exc:
            show_api_error(exc)

page_link(P.SCR001_LOGIN, label="로그인 페이지로", icon="🔐")
