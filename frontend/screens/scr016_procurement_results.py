import site_setup  # noqa: F401

import streamlit as st
import streamlit.components.v1 as components

from api_client import api
from navigation import P
from procurement_ui import relationship_graph_html
from ui import hero
from utils import init_session, require_login, show_api_error

init_session()
require_login()

hero("공공조달 관계분석 결과", "저장된 분석 요약, 근거, 관계 그래프와 경쟁업체 순위를 조회합니다.")

try:
    history = api.list_procurement_analyses(limit=100)
except Exception as exc:
    show_api_error(exc)
    st.stop()

items = history.get("items") or []
if not items:
    st.info("저장된 공공조달 분석 결과가 없습니다. 질문 기반 분석을 먼저 실행하세요.")
    st.page_link(P.SCR018_PROCUREMENT_ANALYSIS, label="질문 기반 분석 열기", icon=":material/psychology:")
    st.stop()

labels = {
    f"#{item['analysis_run_id']} · {item['question'][:80]} · {str(item['created_at'])[:16]}": item["analysis_run_id"]
    for item in items
}
preferred_id = st.session_state.get("selected_procurement_analysis_run_id")
label_options = list(labels)
selected_index = next(
    (index for index, label in enumerate(label_options) if labels[label] == preferred_id),
    0,
)
selected_label = st.selectbox("분석 이력", label_options, index=selected_index)
analysis_run_id = labels[selected_label]
st.session_state.selected_procurement_analysis_run_id = analysis_run_id

try:
    result = api.get_procurement_analysis(analysis_run_id)
except Exception as exc:
    show_api_error(exc)
    st.stop()

st.caption(f"분석 ID #{analysis_run_id} · 유형 {result.get('question_type')} · 생성 {result.get('generated_at')}")
st.markdown(f"### {result.get('question') or ''}")

elapsed_seconds = st.session_state.pop("procurement_analysis_elapsed_seconds", None)
if elapsed_seconds is not None:
    st.success(f"분석이 완료되었습니다. · 소요시간 {elapsed_seconds}초")

metrics = result.get("metrics") or {}
metric_items = [
    (key, value)
    for key, value in metrics.items()
    if isinstance(value, (str, int, float, bool))
][:4]
search_metadata = result.get("search_metadata") or {}
metric_items.append(("Reranker", "적용" if search_metadata.get("reranker_used") else "미적용"))
if metric_items:
    columns = st.columns(len(metric_items))
    for column, (key, value) in zip(columns, metric_items):
        column.metric(str(key), value)

summary_tab, evidence_tab, graph_tab, ranking_tab, report_tab = st.tabs(
    ["분석 요약", "근거 데이터", "관계 그래프", "유사사업·경쟁업체", "보고서"]
)
with summary_tab:
    st.markdown(result.get("answer") or "분석 요약이 없습니다.")
    if search_metadata:
        st.caption(
            "검색 후보 · Vector {vector}건 · 키워드 {lexical}건 · Reranker {reranker}".format(
                vector=search_metadata.get("vector_candidates", 0),
                lexical=search_metadata.get("lexical_candidates", 0),
                reranker="적용" if search_metadata.get("reranker_used") else "미적용",
            )
        )
    warnings = result.get("warnings") or []
    for warning in warnings:
        st.warning(warning)

with evidence_tab:
    evidence = result.get("evidence") or []
    if evidence:
        st.dataframe(
            [
                {
                    "출처": item.get("source_type"),
                    "식별자": item.get("source_id"),
                    "제목": item.get("title"),
                    "설명": item.get("description"),
                    "점수": item.get("score"),
                }
                for item in evidence
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("저장된 근거 데이터가 없습니다.")

with graph_tab:
    nodes, edges = result.get("graph_nodes") or [], result.get("graph_edges") or []
    st.caption(f"노드 {len(nodes)}개 · 관계 {len(edges)}개 (화면에는 최대 노드 45개, 관계 100개 표시)")
    components.html(relationship_graph_html(nodes, edges), height=610, scrolling=True)

with ranking_tab:
    rankings = result.get("rankings") or []
    similar = result.get("similar_bids") or []
    st.markdown("#### 경쟁·협력 및 주요 업체 순위")
    if rankings:
        st.dataframe(
            [
                {"순위": item.get("rank"), "업체": item.get("name"), "점수": item.get("score"), "세부 지표": item.get("metrics")}
                for item in rankings
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("해당 분석 유형의 업체 순위가 없습니다.")
    st.markdown("#### 유사 사업")
    if similar:
        st.dataframe(
            [
                {
                    "공고번호": item.get("bid_notice_no"),
                    "사업명": item.get("title"),
                    "기관": item.get("agency_name"),
                    "업무": item.get("business_type"),
                    "최종점수": item.get("final_score"),
                }
                for item in similar
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("유사 사업 검색 결과가 없습니다.")

with report_tab:
    try:
        report_bytes, _ = api.download_procurement_report(analysis_run_id)
        st.download_button(
            "HTML 보고서 다운로드",
            data=report_bytes,
            file_name=f"procurement-analysis-{analysis_run_id}.html",
            mime="text/html",
            type="primary",
        )
    except Exception as exc:
        show_api_error(exc)

st.divider()
st.page_link(P.SCR018_PROCUREMENT_ANALYSIS, label="새 질문 분석", icon=":material/add_comment:")
