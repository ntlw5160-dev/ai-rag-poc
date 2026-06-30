import site_setup  # noqa: F401

import streamlit as st

from navigation import P, page_link
from utils import init_session

init_session()

st.title("SCR-003 아이디/비밀번호 찾기")
st.caption("비밀번호는 시스템에서 직접 재설정하지 않고 관리자에게 문의합니다.")

tab1, tab2 = st.tabs(["아이디 찾기", "비밀번호 찾기"])

with tab1:
    st.text_input("사용자 이름", key="find_id_name")
    st.text_input("이메일", key="find_id_email")
    st.info("일치하는 계정이 있으면 등록된 이메일로 아이디 안내 메일이 발송됩니다. (PoC: API 미구현)")
    st.button("아이디 찾기", key="find_id_button")

with tab2:
    st.text_input("사용자 아이디", key="find_password_username")
    st.text_input("이메일", key="find_password_email")
    st.warning("비밀번호 재설정은 관리자 문의 방식입니다.")
    st.markdown(
        """
**관리자 문의**
- 이메일: admin@example.com
- 전화: 010-0000-0000
        """
    )

page_link(P.SCR001_LOGIN, label="로그인 페이지로", icon="🔐")
