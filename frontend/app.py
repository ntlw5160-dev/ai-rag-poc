import site_setup  # noqa: F401

import streamlit as st

from navigation import build_navigation
from ui import apply_global_style
from utils import clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="RFP 분석 시스템", page_icon=":material/description:", layout="wide")
apply_global_style()
init_session()

if is_logged_in():
    with st.sidebar:
        st.markdown("### RFP 분석 시스템")
        st.caption(f"{st.session_state.name} - {st.session_state.username}")
        if st.button("로그아웃", use_container_width=True, type="primary"):
            clear_user_session()
            st.rerun()

pg = st.navigation(build_navigation())
if is_logged_in() and st.session_state.get("post_login_redirect"):
    target = st.session_state.pop("post_login_redirect")
    st.switch_page(target)
pg.run()
