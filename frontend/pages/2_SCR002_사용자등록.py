import streamlit as st

from api_client import api
from utils import init_session, show_api_error

st.set_page_config(page_title="SCR-002 사용자 등록", layout="centered")
init_session()

st.title("SCR-002 사용자 등록")
st.caption("신규 사용자가 계정 등록을 신청합니다. · API-USER-001")

with st.form("register_form"):
    username = st.text_input("아이디")
    password = st.text_input("비밀번호", type="password")
    password2 = st.text_input("비밀번호 재입력", type="password")
    name = st.text_input("사용자 이름")
    phone = st.text_input("전화번호")
    email = st.text_input("이메일")
    submitted = st.form_submit_button("등록", type="primary", use_container_width=True)

if submitted:
    if password != password2:
        st.error("비밀번호와 재입력 값이 일치하지 않습니다.")
    else:
        try:
            result = api.register(
                {"username": username, "password": password, "name": name, "email": email, "phone": phone}
            )
            st.success(result["message"])
            st.write(f"user_id: {result['user_id']}, status: {result['status']}")
        except Exception as exc:
            show_api_error(exc)

st.page_link("pages/1_SCR001_로그인.py", label="로그인 페이지로", icon="🔐")
