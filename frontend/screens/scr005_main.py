import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import init_session, load_dashboard_summary, require_login, show_api_error

init_session()
require_login()

hero("Dashboard", "Select a project, upload an RFP document, and run analysis from one focused workspace.")

try:
    summary = load_dashboard_summary()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("RFP documents", summary["rfp_count"])
    c2.metric("Reference docs", summary["ref_count"])
    c3.metric("Completed", summary["completed_count"])
    c4.metric("Pending", summary["pending_count"])
except Exception as exc:
    show_api_error(exc)

st.divider()

project_col, upload_col = st.columns([0.95, 1.05], gap="large")

with project_col:
    st.subheader("Project")
    projects = st.session_state.get("projects") or []
    if st.button("Refresh projects", use_container_width=True):
        try:
            st.session_state.projects = api.list_projects()
            projects = st.session_state.projects
        except Exception as exc:
            show_api_error(exc)

    if not projects:
        st.caption("Create a project before uploading documents.")
        with st.form("new_project"):
            pname = st.text_input("Project name", value="PoC project")
            pdesc = st.text_input("Description", value="RFP analysis PoC")
            if st.form_submit_button("Create project", type="primary", use_container_width=True):
                try:
                    p = api.create_project(
                        {"project_name": pname, "description": pdesc, "created_by": st.session_state.user_id}
                    )
                    st.session_state.selected_project_id = p["project_id"]
                    st.session_state.projects = [p]
                    st.success(f"Project created. ID: {p['project_id']}")
                except Exception as exc:
                    show_api_error(exc)
    else:
        labels = {f"{p['project_id']} - {p['project_name']}": p["project_id"] for p in projects}
        selected = st.selectbox("Select project", list(labels.keys()))
        st.session_state.selected_project_id = labels[selected]

with upload_col:
    st.subheader("RFP upload")
    project_id = st.session_state.selected_project_id or 1
    uploaded = st.file_uploader("PDF file", type=["pdf"])
    title = st.text_input("Document title", value=uploaded.name if uploaded else "")
    if st.button("Upload", type="primary", use_container_width=True) and uploaded:
        try:
            result = api.upload_document(
                {
                    "project_id": str(project_id),
                    "document_type_code": "RFP",
                    "title": title or uploaded.name,
                    "uploader_id": str(st.session_state.user_id),
                },
                uploaded.name,
                uploaded.getvalue(),
            )
            st.session_state.selected_document_id = result["document_id"]
            st.success(result["message"])
        except Exception as exc:
            show_api_error(exc)

st.divider()

st.subheader("Run analysis")
analysis_col, action_col = st.columns([0.8, 1.2], gap="large")

with analysis_col:
    doc_id = st.number_input(
        "RFP document_id",
        min_value=1,
        step=1,
        value=int(st.session_state.get("selected_document_id") or 1),
    )
    memo = st.text_input("Analysis memo", placeholder="Optional context for this analysis")

with action_col:
    st.caption("Results are stored as versions and can be edited or reanalyzed later.")
    a1, a2, a3 = st.columns(3)
    with a1:
        if st.button("Run", type="primary", use_container_width=True):
            try:
                result = api.run_analysis(int(doc_id), st.session_state.user_id, memo or None)
                st.session_state.selected_analysis_id = result["analysis_id"]
                st.session_state.selected_analysis_version_id = result["analysis_version_id"]
                st.success("Analysis completed.")
                st.json(result)
            except Exception as exc:
                show_api_error(exc)
    with a2:
        if st.button("Status", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id") or doc_id
            try:
                st.json(api.get_analysis_status(int(aid)))
            except Exception as exc:
                show_api_error(exc)
    with a3:
        if st.button("Cancel", use_container_width=True):
            aid = st.session_state.get("selected_analysis_id")
            if aid:
                try:
                    st.json(api.cancel_analysis(int(aid)))
                except Exception as exc:
                    show_api_error(exc)
            else:
                st.warning("No analysis ID is selected.")

st.divider()
st.subheader("Quick links")
l1, l2, l3 = st.columns(3)
l1.page_link(P.SCR006_ANALYSIS_RESULT, label="Analysis results", icon=":material/analytics:")
l2.page_link(P.SCR007_ANALYSIS_HISTORY, label="History", icon=":material/history:")
if st.session_state.role == "ADMIN":
    l3.page_link(P.SCR008_ADMIN, label="Admin home", icon=":material/admin_panel_settings:")
else:
    l3.write("")
