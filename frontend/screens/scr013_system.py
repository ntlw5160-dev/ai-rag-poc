import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from constants import RESULT_TYPE_LABELS
from navigation import P, page_link
from utils import init_session, require_admin, show_api_error

RESULT_TYPE_ORDER = ["BIZ", "ELIG", "REQ", "GUIDE", "EVAL", "DOC", "RISK", "ETC"]

init_session()
require_admin()


def load_prompts() -> list[dict]:
    prompts = api.list_prompts()
    st.session_state.prompts = prompts
    return prompts


st.title("SCR-013 시스템 관리")
st.caption("분석 유형별 프롬프트 관리 · GET/PATCH /prompts · 저장된 프롬프트는 qwen3 분석 시 적용됩니다.")

top1, top2 = st.columns([1, 1])
with top1:
    if st.button("프롬프트 목록 새로고침", use_container_width=True):
        try:
            load_prompts()
            st.rerun()
        except Exception as exc:
            show_api_error(exc)
with top2:
    st.caption("저장 후 대시보드에서 해당 PDF 분석을 다시 실행해야 반영됩니다.")

try:
    prompts = st.session_state.get("prompts") or load_prompts()
except Exception as exc:
    show_api_error(exc)
    st.stop()

if not prompts:
    st.warning("프롬프트가 없습니다. 새로고침을 눌러 기본 프롬프트를 생성하세요.")
    st.stop()

prompt_map = {p["result_type_code"]: p for p in prompts}
available_codes = [code for code in RESULT_TYPE_ORDER if code in prompt_map] or RESULT_TYPE_ORDER

st.subheader("저장된 프롬프트 목록")
list_rows = []
for code in RESULT_TYPE_ORDER:
    item = prompt_map.get(code)
    if not item:
        continue
    preview = item.get("prompt_content", "").replace("\n", " ").strip()
    if len(preview) > 60:
        preview = preview[:60] + "..."
    updated = item.get("updated_at")
    if updated:
        updated = str(updated).replace("T", " ")[:19]
    list_rows.append(
        {
            "분석 유형": RESULT_TYPE_LABELS.get(code, code),
            "코드": code,
            "제목": item.get("prompt_title", ""),
            "사용": "사용" if item.get("is_active") else "미사용",
            "수정일": updated or "-",
            "내용 미리보기": preview or "-",
        }
    )

st.dataframe(list_rows, use_container_width=True, hide_index=True)

st.divider()
st.subheader("프롬프트 수정")

if "edit_prompt_code" not in st.session_state:
    st.session_state.edit_prompt_code = available_codes[0]

selected = st.selectbox(
    "수정할 분석 유형",
    available_codes,
    index=available_codes.index(st.session_state.edit_prompt_code)
    if st.session_state.edit_prompt_code in available_codes
    else 0,
    format_func=lambda code: RESULT_TYPE_LABELS.get(code, prompt_map.get(code, {}).get("prompt_title", code)),
)
st.session_state.edit_prompt_code = selected
current = prompt_map.get(selected)
if not current:
    st.error("선택한 분석 유형의 프롬프트를 찾을 수 없습니다. 목록 새로고침을 눌러주세요.")
    st.stop()

with st.form("prompt_edit_form", clear_on_submit=False):
    title = st.text_input(
        "프롬프트 제목",
        value=current.get("prompt_title") or RESULT_TYPE_LABELS.get(selected, selected),
    )
    content = st.text_area("프롬프트 내용", value=current.get("prompt_content", ""), height=280)
    active = st.checkbox("사용 여부 (is_active)", value=bool(current.get("is_active", True)))
    submitted = st.form_submit_button("저장", type="primary", use_container_width=True)

if submitted:
    if not content.strip():
        st.error("프롬프트 내용을 입력하세요.")
    else:
        try:
            result = api.update_prompt(
                selected,
                {
                    "prompt_title": title.strip() or RESULT_TYPE_LABELS.get(selected, selected),
                    "prompt_content": content,
                    "is_active": active,
                },
            )
            load_prompts()
            st.success(result["message"])
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

page_link(P.SCR008_ADMIN, label="관리자 홈")
