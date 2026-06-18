import streamlit as st

from api_client import api
from utils import init_session, require_admin, show_api_error

st.set_page_config(page_title="SCR-010 사용자 정보 수정(관리자)", layout="wide")
init_session()
require_admin()

st.title("SCR-010 사용자 정보 수정 (관리자)")
st.caption("특정 사용자 정보 · 상태 · 권한 수정 · API-USER-004")

user_id = st.number_input("user_id", min_value=1, step=1, value=1)

if st.button("사용자 조회 · GET /users/{user_id}"):
    try:
        st.session_state.admin_edit_user = api.get_user(int(user_id))
    except Exception as exc:
        show_api_error(exc)

user = st.session_state.get("admin_edit_user")
if user:
    with st.form("admin_edit"):
        st.text_input("아이디", value=user["username"], disabled=True)
        name = st.text_input("이름", value=user["name"])
        email = st.text_input("이메일", value=user["email"])
        phone = st.text_input("전화번호", value=user.get("phone") or "")
        role = st.selectbox("권한", ["USER", "ADMIN"], index=0 if user["role"] == "USER" else 1)
        status = st.selectbox(
            "상태",
            ["APPROVED", "PENDING", "REJECTED", "INACTIVE"],
            index=["APPROVED", "PENDING", "REJECTED", "INACTIVE"].index(user["status"]),
        )
        password = st.text_input("새 비밀번호 (선택)", type="password")
        if st.form_submit_button("수정 완료"):
            payload = {"name": name, "email": email, "phone": phone, "role": role, "status": status}
            if password:
                payload["password"] = password
            try:
                st.success(api.update_user(int(user_id), payload)["message"])
            except Exception as exc:
                show_api_error(exc)

st.page_link("pages/9_SCR009_사용자관리.py", label="사용자 관리로")
