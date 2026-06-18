import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from utils import init_session, require_admin, show_api_error

init_session()
require_admin()

st.title("SCR-013 시스템 관리")
st.caption("분석 유형별 프롬프트 관리 · GET/PATCH /prompts")

if st.button("프롬프트 목록 조회"):
    try:
        st.session_state.prompts = api.list_prompts()
    except Exception as exc:
        show_api_error(exc)

prompts = st.session_state.get("prompts", [])
if prompts:
    codes = [p["result_type_code"] for p in prompts]
    selected = st.selectbox(
        "분석 유형",
        codes,
        format_func=lambda c: next(p["prompt_title"] for p in prompts if p["result_type_code"] == c),
    )
    current = next(p for p in prompts if p["result_type_code"] == selected)

    title = st.text_input("prompt_title", value=current["prompt_title"])
    content = st.text_area("prompt_content", value=current["prompt_content"], height=300)
    active = st.checkbox("is_active", value=current["is_active"])

    c1, c2 = st.columns(2)
    with c1:
        if st.button("저장", type="primary"):
            try:
                msg = api.update_prompt(
                    selected, {"prompt_title": title, "prompt_content": content, "is_active": active}
                )
                st.success(msg["message"])
            except Exception as exc:
                show_api_error(exc)
    with c2:
        if st.button("수정 취소"):
            st.rerun()

page_link(P.SCR008_ADMIN, label="관리자 홈")
