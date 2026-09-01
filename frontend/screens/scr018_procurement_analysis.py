from concurrent.futures import ThreadPoolExecutor
import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from procurement_ui import analysis_context_html
from utils import init_session, require_login, show_api_error

init_session()
require_login()

@st.cache_data(ttl=30, show_spinner=False)
def _analysis_health() -> dict:
    try:
        return api.procurement_analysis_health()
    except Exception:
        return {}


def _set_example_question(value: str) -> None:
    st.session_state.procurement_analysis_question = value


health = _analysis_health()
graph_ready = health.get("neo4j") == "ok"
evidence_ready = health.get("vector_index") == "ONLINE"
st.markdown(
    f"""
<div class="analysis-titlebar">
  <div><h1>자연어 질의 분석</h1><p>공공조달 데이터의 관계와 근거를 연결해 분석합니다.</p></div>
  <div class="analysis-statuses">
    <span class="analysis-status">질문 입력 준비</span>
    <span class="analysis-status">Graph {'준비' if graph_ready else '확인 필요'}</span>
    <span class="analysis-status">근거 데이터 {'연결' if evidence_ready else '확인 필요'}</span>
  </div>
</div>
    """,
    unsafe_allow_html=True,
)

st.caption("분석 데이터 범위 · 2022~2025년 · IT 공고 · 용역·물품·공사")

st.markdown("#### 질문 입력")
example_questions = [
    (
        "반복 수주업체",
        "국민건강보험공단이 2022년부터 2025년까지 주로 발주한 IT 사업 분야와 반복 수주업체를 보여줘.",
    ),
    (
        "경쟁구도",
        "AI와 클라우드 관련 사업에 자주 참여한 업체와 수주 실적을 비교해줘.",
    ),
    (
        "타 기관 수행사업",
        "국민건강보험공단의 반복 수주업체가 다른 공공기관에서 수행한 IT 사업도 함께 보여줘.",
    ),
    (
        "유지보수 사업자",
        "통합유지보수 사업의 기존 사업자와 경쟁·협력 가능성이 높은 업체를 분석해줘.",
    ),
]
example_columns = st.columns(len(example_questions))
for column, (label, value) in zip(example_columns, example_questions):
    column.button(
        label,
        key=f"procurement_example_{label}",
        on_click=_set_example_question,
        args=(value,),
        use_container_width=True,
    )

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
    with st.expander("분석 범위 설정", expanded=False):
        business_types = st.multiselect(
            "업무구분",
            ["용역", "물품", "공사"],
            default=["용역", "물품", "공사"],
            help="나라장터 원래 업무구분입니다.",
        )
        it_categories = st.multiselect(
            "IT 세부분야(선택)",
            ["AI", "클라우드", "보안", "데이터", "네트워크", "SW개발", "유지보수", "하드웨어"],
            help="선택하지 않으면 모든 IT 세부분야를 분석합니다.",
        )
    submitted = st.form_submit_button(
        "질문 분석",
        type="primary",
        use_container_width=True,
    )

st.markdown(
    analysis_context_html(
        {
            "question_type": "auto",
            "filters": {
                "start_year": 2022,
                "end_year": 2025,
                "business_types": business_types,
                "it_only": True,
                "it_categories": it_categories,
                "use_gds": True,
            },
            "search_metadata": {},
        }
    ),
    unsafe_allow_html=True,
)

if submitted:
    normalized_question = question.strip()
    if len(normalized_question) < 2:
        st.warning("분석할 질문을 입력하세요.")
        st.stop()
    if not business_types:
        st.warning("업무구분을 하나 이상 선택하세요.")
        st.stop()

    started_at = time.perf_counter()
    status_box = st.empty()
    status_box.info("분석중 · 경과 0초")
    try:
        payload = {
            "question": normalized_question,
            "question_type": "auto",
            "start_year": 2022,
            "end_year": 2025,
            "business_types": business_types,
            "it_only": True,
            "it_categories": it_categories,
            "top_k": 10,
            "generate_summary": True,
            "use_gds": True,
        }
        request_headers = api._headers()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                api._request,
                "POST",
                "/procurement-analysis/run",
                json=payload,
                headers=request_headers,
                timeout=900,
            )
            displayed_elapsed = -1
            while not future.done():
                elapsed = int(time.perf_counter() - started_at)
                if elapsed != displayed_elapsed:
                    status_box.info(f"분석중 · 경과 {elapsed}초")
                    displayed_elapsed = elapsed
                time.sleep(0.2)
            result = future.result()
    except Exception as exc:
        elapsed = int(time.perf_counter() - started_at)
        status_box.error(f"분석실패 · 경과 {elapsed}초")
        show_api_error(exc)
        st.stop()

    analysis_run_id = result.get("analysis_run_id")
    if not analysis_run_id:
        elapsed = int(time.perf_counter() - started_at)
        status_box.error(f"분석실패 · 경과 {elapsed}초")
        st.error("분석은 완료됐지만 저장된 분석 ID를 받지 못했습니다.")
        st.stop()

    elapsed_seconds = round(time.perf_counter() - started_at, 1)
    status_box.success(f"분석완료 · 경과 {elapsed_seconds}초")
    st.session_state.selected_procurement_analysis_run_id = int(analysis_run_id)
    st.session_state.procurement_analysis_elapsed_seconds = elapsed_seconds
    st.switch_page(P.SCR016_PROCUREMENT_RESULTS)
