import streamlit as st

from utils import init_session

st.set_page_config(page_title="SCR-003 아이디/비밀번호 찾기", layout="centered")
init_session()

st.title("SCR-003 아이디/비밀번호 찾기")
st.caption("비밀번호는 시스템에서 직접 재설정하지 않고 관리자에게 문의합니다.")

tab1, tab2 = st.tabs(["아이디 찾기", "비밀번호 찾기"])

with tab1:
    st.text_input("사용자 이름")
    st.text_input("이메일")
    st.info("일치하는 계정이 있으면 등록된 이메일로 아이디 안내 메일이 발송됩니다. (PoC: API 미구현)")
    st.button("아이디 찾기")

with tab2:
    st.text_input("사용자 아이디")
    st.text_input("이메일")
    st.warning("비밀번호 재설정은 관리자 문의 방식입니다.")
    st.markdown(
        """
**관리자 문의**
- 이메일: admin@example.com
- 전화: 010-0000-0000
        """
    )

st.page_link("pages/1_SCR001_로그인.py", label="로그인 페이지로", icon="🔐")
