import streamlit as st

from api_client import api
from utils import init_session, require_admin, show_api_error

st.set_page_config(page_title="SCR-009 사용자 관리", layout="wide")
init_session()
require_admin()

st.title("SCR-009 사용자 관리")
st.caption("사용자 목록 조회 · 승인/반려/삭제(비활성)/수정 · API-USER-002/003/004")

col1, col2 = st.columns(2)
with col1:
    status_filter = st.selectbox("상태", ["", "APPROVED", "PENDING", "REJECTED", "INACTIVE"])
with col2:
    keyword = st.text_input("검색어")

if st.button("목록 조회"):
    params = {}
    if status_filter:
        params["status"] = status_filter
    if keyword:
        params["keyword"] = keyword
    try:
        st.session_state.admin_users = api.list_users(**params)
    except Exception as exc:
        show_api_error(exc)

users = st.session_state.get("admin_users", [])
if users:
    st.dataframe(users, use_container_width=True)
    user_id = st.number_input("대상 user_id", min_value=1, step=1, value=int(users[0]["user_id"]))

    st.subheader("상태 변경 · API-USER-003")
    c1, c2, c3, c4 = st.columns(4)
    for col, status, label in [
        (c1, "APPROVED", "승인"),
        (c2, "REJECTED", "반려"),
        (c3, "INACTIVE", "비활성"),
        (c4, "PENDING", "대기"),
    ]:
        if col.button(label):
            try:
                st.success(api.update_user_status(int(user_id), status)["message"])
            except Exception as exc:
                show_api_error(exc)

    st.page_link("pages/10_SCR010_사용자정보수정_관리자.py", label="상세 수정 (SCR-010)")

st.page_link("pages/8_SCR008_관리자.py", label="관리자 홈")
