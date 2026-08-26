import site_setup  # noqa: F401

import streamlit as st

from navigation import P, build_navigation
from ui import apply_global_style
from utils import clear_persistent_login_token, clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="AI 기반 제안·공공조달 분석 시스템", page_icon=":material/hub:", layout="wide")
apply_global_style()
init_session()

if is_logged_in():
    with st.sidebar:
        st.markdown("### AI 통합 분석 시스템")
        st.caption(f"{st.session_state.name} - {st.session_state.username}")
        if st.button("로그아웃", use_container_width=True, type="primary"):
            clear_persistent_login_token()
            clear_user_session()
            st.switch_page(P.SCR001_LOGIN)

pg = st.navigation(build_navigation())
pg.run()
