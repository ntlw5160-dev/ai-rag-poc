import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-004 사용자 정보 수정", layout="centered")
init_session()
require_login()

st.title("SCR-004 사용자 정보 수정")
st.caption("본인의 이름, 전화번호, 이메일, 비밀번호를 수정합니다. · API-USER-004")

try:
    profile = api.get_user(st.session_state.user_id)
except Exception as exc:
    show_api_error(exc)
    st.stop()

with st.form("profile_form"):
    st.text_input("아이디 (읽기전용)", value=profile["username"], disabled=True)
    name = st.text_input("이름", value=profile.get("name", ""))
    email = st.text_input("이메일", value=profile.get("email", ""))
    phone = st.text_input("전화번호", value=profile.get("phone") or "")
    password = st.text_input("새 비밀번호 (변경 시만)", type="password")
    password2 = st.text_input("새 비밀번호 재입력", type="password")
    submitted = st.form_submit_button("수정 완료", type="primary")

if submitted:
    if password and password != password2:
        st.error("비밀번호와 재입력 값이 일치하지 않습니다.")
    else:
        payload = {"name": name, "email": email, "phone": phone}
        if password:
            payload["password"] = password
        try:
            msg = api.update_user(st.session_state.user_id, payload)
            updated = api.get_user(st.session_state.user_id)
            st.session_state.name = updated["name"]
            st.session_state.email = updated["email"]
            st.session_state.phone = updated.get("phone")
            st.success(msg["message"])
        except Exception as exc:
            show_api_error(exc)
