import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from ui import hero
from utils import init_session, set_user_session, show_api_error

init_session()

hero("Sign in", "Access the RFP analysis workspace.")

left, right = st.columns([1.1, 0.9], gap="large")

with left:
    with st.form("login_form"):
        username = st.text_input("Username", placeholder="Enter your username")
        password = st.text_input("Password", type="password", placeholder="Enter your password")
        remember = st.checkbox("Remember username")
        submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)

    if submitted:
        try:
            data = api.login(username, password)
            set_user_session(data)
            if remember:
                st.session_state.saved_username = username
            st.success(data["message"])
            st.page_link(P.SCR005_MAIN, label="Go to dashboard", icon=":material/dashboard:")
        except Exception as exc:
            show_api_error(exc)

with right:
    st.markdown("### New here?")
    st.caption("Register an account, then use the workspace after approval according to your team policy.")
    page_link(P.SCR002_REGISTER, label="Register", icon=":material/person_add:")
    page_link(P.SCR003_ACCOUNT_RECOVERY, label="Account recovery", icon=":material/search:")
