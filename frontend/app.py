import site_setup  # noqa: F401

import streamlit as st

from navigation import build_navigation
from ui import apply_global_style
from utils import clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="RFP Analysis", page_icon=":material/description:", layout="wide")
apply_global_style()
init_session()

if is_logged_in():
    with st.sidebar:
        st.markdown("### RFP Analysis")
        st.caption(f"{st.session_state.name} - {st.session_state.username}")
        if st.button("Sign out", use_container_width=True, type="primary"):
            clear_user_session()
            st.rerun()

pg = st.navigation(build_navigation())
pg.run()
