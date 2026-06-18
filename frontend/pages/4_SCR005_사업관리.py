import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-005 사업 관리", layout="wide")
init_session()
require_login()

st.title("SCR-005 사업 관리")
st.caption("API-PRJ-001~004")

with st.expander("사업 생성", expanded=True):
    with st.form("create_project"):
        project_name = st.text_input("사업명")
        description = st.text_area("설명")
        if st.form_submit_button("생성"):
            try:
                project = api.create_project(
                    {
                        "project_name": project_name,
                        "description": description,
                        "created_by": st.session_state.user_id,
                    }
                )
                st.session_state.selected_project_id = project["project_id"]
                st.success(f"생성 완료: project_id={project['project_id']}")
            except Exception as exc:
                show_api_error(exc)

keyword = st.text_input("사업 검색")
if st.button("사업 목록 조회"):
    try:
        st.session_state.projects = api.list_projects(keyword or None)
    except Exception as exc:
        show_api_error(exc)

projects = st.session_state.get("projects", [])
if projects:
    st.dataframe(projects, use_container_width=True)
    project_id = st.number_input("상세/수정 project_id", min_value=1, step=1, value=int(projects[0]["project_id"]))
    if st.button("사업 상세 조회"):
        try:
            detail = api.get_project(int(project_id))
            st.session_state.selected_project_id = detail["project_id"]
            st.json(detail)
        except Exception as exc:
            show_api_error(exc)

    with st.form("update_project"):
        new_name = st.text_input("수정 사업명")
        new_desc = st.text_area("수정 설명")
        if st.form_submit_button("사업 수정"):
            try:
                msg = api.update_project(int(project_id), {"project_name": new_name, "description": new_desc})
                st.success(msg["message"])
            except Exception as exc:
                show_api_error(exc)

if st.session_state.get("selected_project_id"):
    st.info(f"선택된 사업 ID: {st.session_state.selected_project_id}")
