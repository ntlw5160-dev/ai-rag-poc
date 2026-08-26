import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import init_session, require_login, show_api_error

init_session()
require_login()

hero(
    "질문 기반 공공조달 관계분석",
    "자유롭게 질문하면 유사사업 검색, 관계분석, GDS와 Reranker 결과를 종합해 답변합니다.",
)

st.caption("분석 데이터 범위 · 2022~2025년 · 물품·공사·용역")

with st.form("procurement_question_form", clear_on_submit=False):
    question = st.text_area(
        "분석 질문",
        key="procurement_analysis_question",
        height=190,
        max_chars=2000,
        placeholder=(
            "예: 국민건강보험공단이 최근 몇 년 동안 주로 발주한 사업 분야와 "
            "반복 수주업체를 분석하고, 해당 업체가 다른 기관에서 수행한 관련 사업도 보여줘."
        ),
    )
    submitted = st.form_submit_button(
        "분석 실행",
        type="primary",
        use_container_width=True,
    )

if submitted:
    normalized_question = question.strip()
    if len(normalized_question) < 2:
        st.warning("분석할 질문을 입력하세요.")
        st.stop()

    started_at = time.perf_counter()
    try:
        with st.spinner("관련 데이터를 검색하고 관계를 분석하고 있습니다. 처음 실행은 시간이 걸릴 수 있습니다."):
            result = api.run_procurement_analysis(
                {
                    "question": normalized_question,
                    "question_type": "auto",
                    "start_year": 2022,
                    "end_year": 2025,
                    "business_types": ["물품", "공사", "용역"],
                    "top_k": 10,
                    "generate_summary": True,
                    "use_gds": True,
                }
            )
    except Exception as exc:
        show_api_error(exc)
        st.stop()

    analysis_run_id = result.get("analysis_run_id")
    if not analysis_run_id:
        st.error("분석은 완료됐지만 저장된 분석 ID를 받지 못했습니다.")
        st.stop()

    st.session_state.selected_procurement_analysis_run_id = int(analysis_run_id)
    st.session_state.procurement_analysis_elapsed_seconds = round(time.perf_counter() - started_at, 1)
    st.switch_page(P.SCR016_PROCUREMENT_RESULTS)
