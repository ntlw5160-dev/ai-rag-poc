import site_setup  # noqa: F401

import streamlit as st

from navigation import build_navigation
from utils import clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="RFP Analysis PoC", page_icon="📄", layout="wide")
init_session()

if is_logged_in():
    with st.sidebar:
        st.caption(f"{st.session_state.name} ({st.session_state.username})")
        if st.button("로그아웃", use_container_width=True):
            clear_user_session()
            st.rerun()

pg = st.navigation(build_navigation())
pg.run()
