import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from constants import RESULT_TYPE_LABELS
from navigation import P, page_link
from utils import init_session, require_admin, show_api_error

RESULT_TYPE_ORDER = ["BIZ", "REQ", "GUIDE", "DOC", "EVAL", "ETC"]

init_session()
require_admin()

st.title("SCR-013 시스템 관리")
st.caption("분석 유형별 프롬프트 관리 · GET/PATCH /prompts · 저장된 프롬프트는 qwen3 분석 시 적용됩니다.")

if st.button("프롬프트 목록 새로고침"):
    st.session_state.pop("prompts", None)

if "prompts" not in st.session_state:
    try:
        st.session_state.prompts = api.list_prompts()
    except Exception as exc:
        show_api_error(exc)

prompts = st.session_state.get("prompts", [])
if not prompts:
    st.info("프롬프트 목록을 불러오는 중이거나 데이터가 없습니다.")
    st.stop()

prompt_map = {p["result_type_code"]: p for p in prompts}
available_codes = [code for code in RESULT_TYPE_ORDER if code in prompt_map]

selected = st.selectbox(
    "분석 유형",
    available_codes,
    format_func=lambda code: RESULT_TYPE_LABELS.get(code, prompt_map[code].get("prompt_title", code)),
)
current = prompt_map[selected]

title = st.text_input(
    "프롬프트 제목",
    value=current.get("prompt_title") or RESULT_TYPE_LABELS.get(selected, selected),
)
content = st.text_area("프롬프트 내용", value=current["prompt_content"], height=300)
active = st.checkbox("사용 여부 (is_active)", value=current["is_active"])

st.caption("프롬프트 내용에 적은 항목·순서·형식 그대로 qwen3 분석 결과에 반영됩니다. 저장 후 대시보드에서 분석을 다시 실행하세요.")

c1, c2 = st.columns(2)
with c1:
    if st.button("저장", type="primary", use_container_width=True):
        try:
            msg = api.update_prompt(
                selected,
                {
                    "prompt_title": title.strip() or RESULT_TYPE_LABELS.get(selected, selected),
                    "prompt_content": content,
                    "is_active": active,
                },
            )
            st.session_state.pop("prompts", None)
            st.success(msg["message"])
            st.rerun()
        except Exception as exc:
            show_api_error(exc)
with c2:
    if st.button("수정 취소", use_container_width=True):
        st.rerun()

page_link(P.SCR008_ADMIN, label="관리자 홈")
