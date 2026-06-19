import site_setup  # noqa: F401

import streamlit as st

from navigation import P
from ui import card_grid, hero
from utils import init_session, is_logged_in

init_session()

hero(
    "RFP Analysis System",
    "Upload RFP documents, run structured analysis, and manage every result as a versioned workflow.",
)

card_grid(
    [
        ("Document intake", "Register RFP and reference PDFs by project."),
        ("Structured analysis", "Split results into business overview, requirements, documents, evaluation, and notes."),
        ("Version control", "Edit results and preserve each revision for traceability."),
        ("Knowledge base", "Prepare reference documents for future RAG-powered search."),
    ]
)

if is_logged_in():
    st.success(f"Signed in as {st.session_state.name}. Open the dashboard from the sidebar.")
    st.page_link(P.SCR005_MAIN, label="Open dashboard", icon=":material/dashboard:")
else:
    st.info("Sign in or register an account to begin.")
    c1, c2 = st.columns(2)
    with c1:
        st.page_link(P.SCR001_LOGIN, label="Sign in", icon=":material/login:")
    with c2:
        st.page_link(P.SCR002_REGISTER, label="Register", icon=":material/person_add:")

st.divider()
st.subheader("Product map")
st.dataframe(
    [
        {"Screen": "Sign in", "Purpose": "Authenticate users", "API": "POST /auth/login"},
        {"Screen": "Dashboard", "Purpose": "Select projects, upload RFPs, run analysis", "API": "/documents, /analyses"},
        {"Screen": "Analysis results", "Purpose": "Review, edit, and request reanalysis", "API": "/analysis-results"},
        {"Screen": "History", "Purpose": "Browse result versions", "API": "/analysis-versions"},
        {"Screen": "Admin", "Purpose": "Manage users, knowledge jobs, and prompts", "API": "/users, /knowledge, /prompts"},
    ],
    use_container_width=True,
    hide_index=True,
)
