import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import card_grid, hero
from utils import clear_user_session, init_session, require_admin, show_api_error

init_session()
require_admin()

hero("Admin home", "Monitor users, knowledge jobs, analysis jobs, and system configuration.")

try:
    users = api.list_users()
    pending = len([u for u in users if u.get("status") == "PENDING"])
    jobs = api.list_knowledge_jobs()
    analyses = api.list_analyses()
    c1, c2, c3 = st.columns(3)
    c1.metric("Pending users", pending)
    c2.metric("Knowledge jobs", len(jobs))
    c3.metric("Analysis jobs", len(analyses))
except Exception as exc:
    show_api_error(exc)

st.divider()
st.subheader("Admin tools")
card_grid(
    [
        ("User management", "Approve accounts, update status, and edit user information."),
        ("Knowledge management", "Upload reference material and track knowledge build jobs."),
        ("System prompts", "Maintain prompts by analysis result type."),
    ]
)

m1, m2, m3 = st.columns(3)
m1.page_link(P.SCR009_USER_MGMT, label="Users", icon=":material/group:")
m2.page_link(P.SCR011_KNOWLEDGE, label="Knowledge", icon=":material/library_books:")
m3.page_link(P.SCR013_SYSTEM, label="System", icon=":material/settings:")

st.divider()
if st.button("Sign out"):
    clear_user_session()
    st.rerun()
