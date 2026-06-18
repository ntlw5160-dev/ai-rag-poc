import streamlit as st

from api_client import api
from utils import init_session, set_user_session, show_api_error

st.set_page_config(page_title="SCR-001 로그인", layout="centered")
init_session()

st.title("SCR-001 로그인")
st.caption("API-AUTH-001 POST /auth/login")

with st.form("login_form"):
    username = st.text_input("아이디")
    password = st.text_input("비밀번호", type="password")
    submitted = st.form_submit_button("로그인", type="primary")

if submitted:
    try:
        data = api.login(username, password)
        set_user_session(data)
        st.success(data["message"])
        st.info(f"역할: {data['role']}")
    except Exception as exc:
        show_api_error(exc)
