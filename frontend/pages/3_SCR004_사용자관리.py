import streamlit as st

from api_client import api
from utils import init_session, require_admin, show_api_error

st.set_page_config(page_title="SCR-004 사용자 관리", layout="wide")
init_session()
require_admin()

st.title("SCR-004 사용자 관리")
st.caption("API-USER-002/003/004")

col1, col2 = st.columns(2)
with col1:
    status_filter = st.selectbox("상태 필터", ["", "APPROVED", "PENDING", "REJECTED", "INACTIVE"])
with col2:
    keyword = st.text_input("검색어")

if st.button("목록 조회"):
    try:
        params = {}
        if status_filter:
            params["status"] = status_filter
        if keyword:
            params["keyword"] = keyword
        users = api.list_users(**params)
        st.session_state.admin_users = users
    except Exception as exc:
        show_api_error(exc)

users = st.session_state.get("admin_users", [])
if users:
    st.dataframe(users, use_container_width=True)
    user_id = st.number_input("대상 user_id", min_value=1, step=1)
    new_status = st.selectbox("변경 상태", ["APPROVED", "PENDING", "REJECTED", "INACTIVE"])
    if st.button("상태 변경"):
        try:
            msg = api.update_user_status(int(user_id), new_status)
            st.success(msg["message"])
        except Exception as exc:
            show_api_error(exc)

    st.divider()
    st.subheader("사용자 정보 수정")
    with st.form("edit_user"):
        name = st.text_input("이름")
        email = st.text_input("이메일")
        phone = st.text_input("전화번호")
        role = st.selectbox("권한", ["USER", "ADMIN"])
        if st.form_submit_button("정보 수정"):
            payload = {"name": name, "email": email, "phone": phone, "role": role}
            try:
                msg = api.update_user(int(user_id), payload)
                st.success(msg["message"])
            except Exception as exc:
                show_api_error(exc)
