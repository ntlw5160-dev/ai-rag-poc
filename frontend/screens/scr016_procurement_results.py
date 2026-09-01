import site_setup  # noqa: F401

import re

import streamlit as st
import streamlit.components.v1 as components

from api_client import api
from navigation import P
from procurement_ui import (
    DEFAULT_PROCUREMENT_AGENCY_NAMES,
    analysis_context_html,
    awarded_supplier_path_graph,
    escape_markdown_tildes,
    filter_relationship_graph,
    hide_internal_parameter_markers,
    merge_other_agency_business_rows,
    relationship_graph_html,
    result_graph_view_mode,
    scoped_agency_graph,
)
from utils import init_session, require_login, show_api_error


METRIC_LABELS = {
    "bid_notice_no": "공고번호",
    "bid_count": "분석 공고 수",
    "agency_key": "기관명",
    "agency_name": "기관명",
    "it_bid_count": "분석 공고 수",
    "repeat_award_suppliers": "반복 수주업체 수",
    "common_supplier_count": "공통 수주업체 수",
    "similar_bid_count": "유사 공고 수",
    "supplier_count": "참여업체 수",
    "participant_supplier_count": "참여업체 수",
    "maintenance_bid_count": "유지보수 공고 수",
    "supplier_key": "업체명",
    "supplier_name": "업체명",
    "contract_count": "계약 수",
    "winner_count": "수주업체 수",
    "bidder_only_supplier_count": "투찰만 한 업체 수",
    "incumbent_supplier_count": "기존 사업자 수",
    "gds_scope": "네트워크 분석 범위",
}

QUESTION_TYPE_LABELS = {
    "agency_relationship": "기관 중심 사업관계",
    "supplier_expansion": "업체 사업영역 확장",
    "competition_landscape": "특정 사업 경쟁구도",
    "maintenance_relationship": "유지보수 경쟁·협력",
    "market_ecosystem": "신규사업 시장 생태계",
    "auto": "자동 판별",
}

INTERNAL_TERM_LABELS = {
    "supplier_key": "업체명",
    "supplier_name": "업체명",
    "contract_count": "계약 수",
    "bid_count": "분석 공고 수",
    "agency_key": "기관명",
    "agency_name": "기관명",
    "it_bid_count": "분석 공고 수",
    "repeat_award_suppliers": "반복 수주업체 수",
    "common_supplier_count": "공통 수주업체 수",
    "similar_bid_count": "유사 공고 수",
    "winner_count": "수주업체 수",
    "bidder_only_supplier_count": "투찰만 한 업체 수",
    "supplier_count": "참여업체 수",
    "participant_supplier_count": "참여업체 수",
    "maintenance_bid_count": "유지보수 공고 수",
    "incumbent_supplier_count": "기존 사업자 수",
    "primary_scope": "질문 대상 범위",
    "other_agency_scope": "다른 공공기관 범위",
    "rankings": "순위",
    "top_categories": "주요 사업 분야",
    "top_it_categories": "주요 IT 분야",
    "new_agencies": "신규 거래기관",
    "new_categories": "신규 사업 분야",
    "new_technologies": "신규 기술 분야",
    "category_timeline": "사업 분야 연도별 변화",
    "technology_timeline": "기술 분야 연도별 변화",
    "other_agency_business": "다른 공공기관 수행사업",
    "similar_bids": "유사 사업",
    "project_titles": "관련 사업명",
    "award_count": "수주 건수",
    "win_count": "수주 건수",
    "participation_count": "참여 건수",
    "reranker_status": "유사도 재정렬 상태",
    "reranker_used": "유사도 재정렬 적용 여부",
    "final_score": "종합 유사도",
}

SOURCE_TYPE_LABELS = {
    "BidNotice": "입찰공고",
    "Contract": "계약",
    "Supplier": "업체",
    "Agency": "기관",
    "OrderPlan": "발주계획",
    "Prespec": "사전규격",
    "Category": "사업 분류",
    "Technology": "기술 분야",
    "BusinessType": "업무구분",
    "ITDomain": "IT 세부분야",
    "Region": "지역",
    "Project": "프로젝트",
    "Document": "문서",
    "Chunk": "문서 근거",
}


def _metric_label(key: str) -> str:
    return METRIC_LABELS.get(key, "분석 지표")


def _source_type_label(source_type: str | None) -> str:
    if not source_type:
        return "-"
    return SOURCE_TYPE_LABELS.get(source_type, "분석 근거")


def _display_metrics(result: dict) -> list[tuple[str, object]]:
    metrics = result.get("metrics") or {}
    agency_results = metrics.get("agency_results") or []
    agency_name = metrics.get("agency_name")
    if not agency_name:
        agency_key = metrics.get("agency_key")
        expected_id = f"Agency:{agency_key}" if agency_key else None
        agency_name = next(
            (
                node.get("name")
                for node in (result.get("graph_nodes") or [])
                if node.get("label") == "Agency"
                and (expected_id is None or node.get("id") == expected_id)
                and node.get("name")
            ),
            None,
        )

    supplier_name = metrics.get("supplier_name") or (result.get("filters") or {}).get("supplier_name")
    if not supplier_name:
        supplier_key = metrics.get("supplier_key")
        expected_id = f"Supplier:{supplier_key}" if supplier_key else None
        supplier_name = next(
            (
                node.get("name")
                for node in (result.get("graph_nodes") or [])
                if node.get("label") == "Supplier"
                and (expected_id is None or node.get("id") == expected_id)
                and node.get("name")
            ),
            None,
        )

    if str(result.get("question_type") or "") == "agency_relationship":
        if len(agency_results) > 1:
            values = [("agency_name", f"{len(agency_results)}개 기관")]
            if (
                metrics.get("target_agency_ranking_mode")
                == "common_suppliers_across_all_agencies"
            ):
                values.append(
                    ("common_supplier_count", metrics.get("common_supplier_count", 0))
                )
            return values
        graph_nodes = result.get("graph_nodes") or []
        values = {
            "bid_count": metrics.get("bid_count", metrics.get("it_bid_count", 0)),
            "agency_name": agency_name or metrics.get("agency_key") or "-",
            "contract_count": metrics.get(
                "contract_count",
                len({node.get("id") for node in graph_nodes if node.get("label") == "Contract"}),
            ),
            "participant_supplier_count": metrics.get(
                "participant_supplier_count",
                metrics.get(
                    "supplier_count",
                    len({node.get("id") for node in graph_nodes if node.get("label") == "Supplier"}),
                ),
            ),
            "repeat_award_suppliers": metrics.get("repeat_award_suppliers", 0),
        }
        return [(key, values[key]) for key in (
            "bid_count",
            "agency_name",
            "contract_count",
            "participant_supplier_count",
            "repeat_award_suppliers",
        )]

    items: list[tuple[str, object]] = []
    agency_added = False
    supplier_added = False
    for key, value in metrics.items():
        if key in {"agency_key", "agency_name"}:
            if not agency_added:
                items.append(("agency_name", agency_name or value))
                agency_added = True
            continue
        if key in {"supplier_key", "supplier_name"}:
            if not supplier_added:
                items.append(("supplier_name", supplier_name or value))
                supplier_added = True
            continue
        if isinstance(value, (str, int, float, bool)):
            items.append((key, value))
    return items


def _question_top_k(question: str) -> int | None:
    for pattern in (
        r"\btop\s*(\d{1,2})(?!\d)",
        r"상위\s*(\d{1,2})\s*(?:개|곳|개사|위)?",
        r"(\d{1,2})\s*(?:개|곳|개사|위)\s*까지만",
    ):
        match = re.search(pattern, question or "", flags=re.IGNORECASE)
        if match:
            return max(3, min(30, int(match.group(1))))
    return None


def _display_answer(answer: str | None) -> str:
    """Hide internal score field names from new and previously saved analyses."""
    text = answer or "분석 요약이 없습니다."
    text = re.sub(
        r"`\s*final_score\s*[:=]\s*([^`]+)`",
        r"\1",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"`?\bfinal_score\b`?\s*[:=]\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = hide_internal_parameter_markers(text)
    for internal_name, korean_name in INTERNAL_TERM_LABELS.items():
        text = re.sub(
            rf"`?\b{re.escape(internal_name)}\b`?",
            korean_name,
            text,
            flags=re.IGNORECASE,
        )
    return escape_markdown_tildes(text)


def _project_text(metrics: dict, *, limit: int = 6) -> str:
    projects = metrics.get("projects") or []
    titles = [str(item.get("title")) for item in projects if item and item.get("title")]
    if not titles:
        titles = [str(title) for title in (metrics.get("project_titles") or []) if title]
    titles = list(dict.fromkeys(titles))
    if not titles:
        return "-"
    suffix = f" 외 {len(titles) - limit}건" if len(titles) > limit else ""
    return " · ".join(titles[:limit]) + suffix


def _ranking_rows(question_type: str, rankings: list[dict]) -> tuple[str, list[dict]]:
    rows: list[dict] = []
    if question_type in {"competition_landscape", "market_ecosystem"}:
        for item in rankings:
            detail = item.get("metrics") or {}
            rows.append(
                {
                    "순위": item.get("rank"),
                    "업체": item.get("name"),
                    "참여 건수": detail.get("participation_count", 0),
                    "수주 건수": detail.get("win_count", 0),
                    "참여 사업": _project_text(detail),
                }
            )
        return "수주 실적 보유 경쟁업체 순위", rows
    if question_type == "agency_relationship":
        for item in rankings:
            detail = item.get("metrics") or {}
            agency_awards = detail.get("agency_awards") or []
            if agency_awards:
                rows.append(
                    {
                        "순위": item.get("rank"),
                        "업체": item.get("name"),
                        "기관별 수주 건수": " · ".join(
                            f"{agency.get('agency_name')}: {int(agency.get('award_count') or 0):,}건"
                            for agency in agency_awards
                        ),
                        "합계 수주 건수": detail.get("award_count", 0),
                        "수주 사업": _project_text(detail),
                    }
                )
                continue
            rows.append(
                {
                    "순위": item.get("rank"),
                    "업체": item.get("name"),
                    "수주 건수": detail.get("award_count", 0),
                    "수주 사업": _project_text(detail),
                }
            )
        return "반복 수주업체 순위", rows
    if question_type == "supplier_expansion":
        for item in rankings:
            detail = item.get("metrics") or {}
            rows.append(
                {
                    "순위": item.get("rank"),
                    "기관": item.get("name"),
                    "계약 건수": detail.get("contract_count", 0),
                    "관련 사업": _project_text(detail),
                }
            )
        return "주요 거래기관 순위", rows
    if question_type == "maintenance_relationship":
        for item in rankings:
            detail = item.get("metrics") or {}
            rows.append(
                {
                    "순위": item.get("rank"),
                    "업체": item.get("name"),
                    "수주 건수": detail.get("win_count", 0),
                    "참여 건수": detail.get("participation_count", 0),
                    "관련 사업": _project_text(detail),
                }
            )
        return "유지보수 사업자 순위", rows
    return "주요 분석 대상 순위", [
        {"순위": item.get("rank"), "대상": item.get("name"), "관련 사업": _project_text(item.get("metrics") or {})}
        for item in rankings
    ]


def _render_similar_and_rankings(
    question_type: str,
    rankings: list[dict],
    similar: list[dict],
    question: str,
    other_agency_business: list[dict] | None = None,
    agency_results: list[dict] | None = None,
    ranking_mode: str | None = None,
    bidder_only_rankings: list[dict] | None = None,
) -> None:
    other_agency_business = merge_other_agency_business_rows(other_agency_business or [])
    agency_results = agency_results or []
    bidder_only_rankings = bidder_only_rankings or []
    display_top_k = _question_top_k(question)
    if display_top_k is not None:
        if (
            question_type == "agency_relationship"
            and len(agency_results) > 1
            and ranking_mode != "common_suppliers_across_all_agencies"
        ):
            rankings = [
                item
                for agency_result in agency_results
                for item in (agency_result.get("rankings") or [])[:display_top_k]
            ]
        else:
            rankings = rankings[:display_top_k]
        bidder_only_rankings = bidder_only_rankings[:display_top_k]
        similar = similar[:display_top_k]
        ranked_supplier_keys = {
            str(item.get("key")) for item in rankings if item.get("key")
        }
        ranked_supplier_names = {str(item.get("name")) for item in rankings if item.get("name")}
        if ranked_supplier_keys or ranked_supplier_names:
            other_agency_business = [
                item
                for item in (other_agency_business or [])
                if (
                    item.get("supplier_key") is not None
                    and str(item.get("supplier_key")) in ranked_supplier_keys
                )
                or str(item.get("supplier_name")) in ranked_supplier_names
            ]
    exact_bid_lookup = bool(re.search(r"(?:입찰\s*)?공고\s*번호", question or ""))
    no_common_suppliers = (
        question_type == "agency_relationship"
        and len(agency_results) > 1
        and ranking_mode == "common_suppliers_across_all_agencies"
        and not rankings
    )
    if exact_bid_lookup:
        st.markdown("#### 낙찰업체")
        if rankings:
            st.dataframe(
                [
                    {
                        "업체": item.get("name"),
                        "낙찰·계약 건수": (item.get("metrics") or {}).get("award_count", 0),
                        "수주 사업": _project_text(item.get("metrics") or {}),
                    }
                    for item in rankings
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("해당 공고의 낙찰업체가 확인되지 않았습니다.")
    elif (
        question_type == "agency_relationship"
        and len(agency_results) > 1
        and ranking_mode == "common_suppliers_across_all_agencies"
    ):
        st.markdown("#### 모든 대상 기관의 공통 수주업체 순위")
        _, common_rows = _ranking_rows(question_type, rankings)
        if common_rows:
            st.dataframe(common_rows, use_container_width=True, hide_index=True)
        else:
            agency_names = [
                str(item.get("agency_name"))
                for item in agency_results
                if item.get("agency_name")
            ]
            if agency_names:
                st.info(f"{'과 '.join(agency_names)} 모두에서 수주한 업체가 없습니다.")
            else:
                st.info("모든 대상 기관에서 수주한 공통 업체가 없습니다.")
    else:
        heading, rows = _ranking_rows(question_type, rankings)
        st.markdown(f"#### {heading}")
        if rows:
            st.dataframe(rows, use_container_width=True, hide_index=True)
        else:
            st.info("해당 조건의 업체 순위가 없습니다.")

    if (
        question_type in {"competition_landscape", "market_ecosystem"}
        and not exact_bid_lookup
        and bidder_only_rankings
    ):
        st.markdown("#### 투찰만 한 경쟁업체")
        st.caption("유사 사업에 실제 참여했지만 수주 이력은 확인되지 않은 업체입니다.")
        st.dataframe(
            [
                {
                    "순위": item.get("rank"),
                    "업체": item.get("name"),
                    "참여 건수": (item.get("metrics") or {}).get(
                        "participation_count", 0
                    ),
                    "참여 사업": _project_text(item.get("metrics") or {}),
                }
                for item in bidder_only_rankings
            ],
            use_container_width=True,
            hide_index=True,
        )

    if question_type == "agency_relationship" and not no_common_suppliers:
        st.markdown(
            "#### 공통 수주업체의 다른 공공기관 수행사업"
            if ranking_mode == "common_suppliers_across_all_agencies"
            else "#### 반복 수주업체의 다른 공공기관 수행사업"
        )
        if other_agency_business:
            st.dataframe(
                [
                    {
                        "업체": item.get("supplier_name"),
                        "기관 역할": item.get("institution_role") or "미분류",
                        "다른 공공기관": item.get("agency_name"),
                        "수행 건수": item.get("contract_count"),
                        "수행 사업명": " · ".join(str(title) for title in (item.get("contract_titles") or []) if title) or "-",
                    }
                    for item in other_agency_business
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("선택한 반복 수주업체의 다른 공공기관 수행사업이 확인되지 않았습니다.")

    if exact_bid_lookup:
        st.markdown("#### 조회 기준")
        st.caption("공고번호를 직접 조회한 결과이며 유사 공고는 관계 그래프와 순위에서 제외했습니다.")
    else:
        st.markdown("#### 입력 질문과 유사한 사업")
        st.caption(f"아래 사업은 입력한 질문 전체를 검색 기준으로 찾았습니다: “{question}”")
    if similar and not exact_bid_lookup:
        st.dataframe(
            [
                {
                    "공고번호": item.get("bid_notice_no"),
                    "사업명": item.get("title"),
                    "기관": item.get("agency_name"),
                    "업무": item.get("business_type"),
                    "IT 여부": "IT" if item.get("is_it") else "-",
                    "IT 분야": " · ".join(item.get("it_categories") or []),
                    "벡터 유사도": item.get("vector_score"),
                    "키워드": item.get("lexical_score"),
                    "재정렬 점수": item.get("reranker_score"),
                    "종합 유사도": item.get("final_score"),
                }
                for item in similar
            ],
            use_container_width=True,
            hide_index=True,
        )
    elif not exact_bid_lookup:
        st.info("유사 사업 검색 결과가 없습니다.")


@st.fragment
def _render_relationship_graph(result: dict, analysis_run_id: int) -> None:
    """Render graph controls without rerunning and resetting the parent tabs."""
    nodes, edges = result.get("graph_nodes") or [], result.get("graph_edges") or []
    graph_mode = result_graph_view_mode(result)
    filters = result.get("filters") or {}
    scoped_agency_names = list(filters.get("agency_names") or [])
    if not scoped_agency_names and filters.get("agency_name"):
        scoped_agency_names = [
            name.strip()
            for name in str(filters["agency_name"]).split(" · ")
            if name.strip()
        ]
    if not scoped_agency_names and result.get("question_type") == "supplier_expansion":
        scoped_agency_names = list(DEFAULT_PROCUREMENT_AGENCY_NAMES)
    if graph_mode == "supplier_timeline" and scoped_agency_names:
        nodes, edges = scoped_agency_graph(nodes, edges, scoped_agency_names)
    ranking_mode = str((result.get("metrics") or {}).get("target_agency_ranking_mode") or "")
    if graph_mode == "procurement_path" and ranking_mode in {
        "single_agency_repeat_awards",
        "per_agency_repeat_awards",
    }:
        nodes, edges = awarded_supplier_path_graph(nodes, edges)
    graph_types = ["전체"] + [
        name
        for name in ("용역", "물품", "공사")
        if name in ((result.get("filters") or {}).get("business_types") or [])
    ]
    graph_type = st.selectbox("업무구분", graph_types, key=f"graph_type_{analysis_run_id}")
    type_nodes, type_edges = filter_relationship_graph(
        nodes,
        edges,
        business_type=None if graph_type == "전체" else graph_type,
    )
    connected_ids = {
        str(edge.get(endpoint))
        for edge in type_edges
        for endpoint in ("source", "target")
    }
    supplier_nodes = sorted(
        (
            node
            for node in type_nodes
            if node.get("label") == "Supplier" and str(node.get("id")) in connected_ids
        ),
        key=lambda node: str(node.get("name") or ""),
    )
    supplier_by_id = {
        str(node.get("id")): node
        for node in supplier_nodes
        if node.get("id") is not None
    }
    supplier_search = st.text_input(
        "업체 검색",
        placeholder="업체명 일부를 입력하세요. 예: 인지테크",
        key=f"graph_supplier_search_{analysis_run_id}_{graph_type}",
    ).strip()
    normalized_supplier_search = supplier_search.replace(" ", "").lower()
    filtered_supplier_ids = [
        supplier_id
        for supplier_id, supplier in supplier_by_id.items()
        if not normalized_supplier_search
        or normalized_supplier_search
        in str(supplier.get("name") or supplier_id).replace(" ", "").lower()
    ]
    supplier_options: list[str | None] = [None, *filtered_supplier_ids]

    def _supplier_option_label(supplier_id: str | None) -> str:
        if supplier_id is None:
            if supplier_search and not filtered_supplier_ids:
                return "검색 결과 없음"
            if supplier_search:
                return f"검색 결과 전체 ({len(filtered_supplier_ids)}개)"
            return f"전체 관련업체 ({len(supplier_by_id)}개)"
        supplier = supplier_by_id[supplier_id]
        return str(supplier.get("name") or supplier_id)

    supplier_select_key = f"graph_supplier_{analysis_run_id}_{graph_type}"
    if st.session_state.get(supplier_select_key) not in supplier_options:
        st.session_state[supplier_select_key] = None
    selected_supplier_id = st.selectbox(
        "업체 선택",
        supplier_options,
        format_func=_supplier_option_label,
        key=supplier_select_key,
        help="전체 관련 업체 중 검색 결과에 해당하는 업체를 선택합니다.",
    )
    if supplier_search:
        st.caption(f"업체 검색 결과 {len(filtered_supplier_ids)}개 · 전체 관련업체 {len(supplier_by_id)}개")
    else:
        st.caption(f"관련 업체 {len(supplier_by_id)}개를 모두 제공합니다. 검색 후 원하는 업체를 선택하세요.")
    display_nodes, display_edges = filter_relationship_graph(
        nodes,
        edges,
        business_type=None if graph_type == "전체" else graph_type,
        supplier_id=selected_supplier_id,
    )
    st.caption(
        f"선택 범위 노드 {len(display_nodes)}개 · 관계 {len(display_edges)}개 · 업체를 선택하면 해당 업체의 관련 사업을 모두 표시합니다."
    )
    components.html(
        relationship_graph_html(
            display_nodes,
            display_edges,
            priority_node_ids={selected_supplier_id} if selected_supplier_id else set(),
            max_bid_nodes=max(18, len(display_nodes)) if selected_supplier_id else 18,
            graph_mode=graph_mode,
        ),
        height=810,
        scrolling=False,
    )


init_session()
require_login()

st.markdown(
    """
<div class="analysis-titlebar">
  <div><h1>공공조달 관계분석</h1><p>질문 해석부터 관계 그래프와 근거 데이터까지 한 화면에서 확인합니다.</p></div>
  <div class="analysis-statuses">
    <span class="analysis-status">질문 해석 완료</span>
    <span class="analysis-status">Graph 분석 완료</span>
    <span class="analysis-status">근거 데이터 연결</span>
  </div>
</div>
    """,
    unsafe_allow_html=True,
)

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
label_by_id = {run_id: label for label, run_id in labels.items()}
try:
    preferred_id = int(preferred_id) if preferred_id is not None else None
except (TypeError, ValueError):
    preferred_id = None
if preferred_id not in label_by_id:
    preferred_id = labels[label_options[0]]

history_selector_key = "procurement_analysis_history_selector"
current_selector_label = st.session_state.get(history_selector_key)
if labels.get(current_selector_label) != preferred_id:
    st.session_state[history_selector_key] = label_by_id[preferred_id]


def _select_procurement_history() -> None:
    selected = st.session_state.get(history_selector_key)
    if selected in labels:
        st.session_state.selected_procurement_analysis_run_id = labels[selected]


selected_label = st.selectbox(
    "분석 이력",
    label_options,
    key=history_selector_key,
    on_change=_select_procurement_history,
)
analysis_run_id = labels[selected_label]
st.session_state.selected_procurement_analysis_run_id = analysis_run_id


@st.dialog("분석 이력 일괄 삭제 확인")
def _confirm_delete_analyses(run_ids: list[int], selected_items: list[dict]) -> None:
    st.warning(
        f"선택한 분석 이력 {len(run_ids)}건과 저장된 보고서 데이터가 삭제됩니다. "
        "나라장터 원본 수집 데이터와 Neo4j 데이터는 삭제되지 않습니다."
    )
    for item in selected_items[:10]:
        st.caption(f"#{item.get('analysis_run_id')} · {str(item.get('question') or '')[:100]}")
    if len(selected_items) > 10:
        st.caption(f"외 {len(selected_items) - 10}건")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button("선택 항목 삭제", type="primary", use_container_width=True, key="confirm_bulk_delete_analysis"):
            try:
                api.delete_procurement_analyses(run_ids)
                if st.session_state.get("selected_procurement_analysis_run_id") in run_ids:
                    st.session_state.selected_procurement_analysis_run_id = None
                st.session_state.procurement_analysis_delete_selection = []
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    with no_column:
        if st.button("취소", use_container_width=True, key="cancel_bulk_delete_analysis"):
            st.rerun()


with st.popover("이력 여러 개 삭제", icon=":material/delete:"):
    delete_labels = st.multiselect(
        "삭제할 분석 이력",
        label_options,
        key="procurement_analysis_delete_selection",
        placeholder="삭제할 이력을 여러 개 선택하세요",
    )
    st.caption(f"{len(delete_labels)}건 선택")
    if st.button(
        "선택 항목 삭제",
        type="primary",
        use_container_width=True,
        disabled=not delete_labels,
        key="open_bulk_delete_analysis",
    ):
        delete_ids = [labels[label] for label in delete_labels]
        delete_items = [
            item for item in items if item.get("analysis_run_id") in delete_ids
        ]
        _confirm_delete_analyses(delete_ids, delete_items)

try:
    result = api.get_procurement_analysis(analysis_run_id)
except Exception as exc:
    show_api_error(exc)
    st.stop()

question_type_code = str(result.get("question_type") or "")
st.caption(
    f"분석 ID #{analysis_run_id} · 유형 {QUESTION_TYPE_LABELS.get(question_type_code, '공공조달 관계분석')} "
    f"· 생성 {result.get('generated_at')}"
)
st.markdown(f"### {result.get('question') or ''}")

elapsed_seconds = st.session_state.pop("procurement_analysis_elapsed_seconds", None)
if elapsed_seconds is not None:
    st.success(f"분석이 완료되었습니다. · 소요시간 {elapsed_seconds}초")

st.markdown(analysis_context_html(result), unsafe_allow_html=True)

metrics = result.get("metrics") or {}
metric_items = _display_metrics(result)[:5]
search_metadata = result.get("search_metadata") or {}
reranker_status_labels = {
    "applied": "적용",
    "no_candidates": "후보 없음",
    "no_scores": "점수 없음",
    "disabled": "비활성",
    "error": "서비스 오류",
    "not_requested": "미요청",
}
reranker_status = str(search_metadata.get("reranker_status") or "")
reranker_display = reranker_status_labels.get(
    reranker_status,
    "적용" if search_metadata.get("reranker_used") else "미적용",
)
metric_items.append(("Reranker", reranker_display))
if metric_items:
    columns = st.columns(len(metric_items))
    for column, (key, value) in zip(columns, metric_items):
        label = "유사사업 참고목록 재정렬" if key == "Reranker" else _metric_label(str(key))
        column.metric(label, value)

agency_results = metrics.get("agency_results") or []
if question_type_code == "agency_relationship" and len(agency_results) > 1:
    st.markdown("#### 기관별 분석 지표")
    st.dataframe(
        [
            {
                "기관": item.get("agency_name"),
                "분석 공고 수": item.get("bid_count", 0),
                "계약 수": item.get("contract_count", 0),
                "참여업체 수": item.get("participant_supplier_count", 0),
                "반복 수주업체 수": item.get("repeat_award_suppliers", 0),
            }
            for item in agency_results
        ],
        use_container_width=True,
        hide_index=True,
    )

st.markdown("### 분석 결과 미리보기")
preview_summary, preview_graph, preview_evidence = st.columns([0.9, 1.15, 1.15], gap="medium")
with preview_summary:
    with st.container(border=True, height=470):
        st.markdown('<div class="analysis-preview-title">분석 요약</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="analysis-preview-caption">질문의 핵심 결론과 판단 근거입니다.</div>',
            unsafe_allow_html=True,
        )
        st.markdown(_display_answer(result.get("answer")))

graph_view_mode = result_graph_view_mode(result)
preview_nodes, preview_edges = filter_relationship_graph(
    result.get("graph_nodes") or [],
    result.get("graph_edges") or [],
)
preview_filters = result.get("filters") or {}
preview_agency_names = list(preview_filters.get("agency_names") or [])
if not preview_agency_names and preview_filters.get("agency_name"):
    preview_agency_names = [
        name.strip()
        for name in str(preview_filters["agency_name"]).split(" · ")
        if name.strip()
    ]
if not preview_agency_names and result.get("question_type") == "supplier_expansion":
    preview_agency_names = list(DEFAULT_PROCUREMENT_AGENCY_NAMES)
if graph_view_mode == "supplier_timeline" and preview_agency_names:
    preview_nodes, preview_edges = scoped_agency_graph(
        preview_nodes,
        preview_edges,
        preview_agency_names,
    )
preview_ranking_mode = str(
    (result.get("metrics") or {}).get("target_agency_ranking_mode") or ""
)
if graph_view_mode == "procurement_path" and preview_ranking_mode in {
    "single_agency_repeat_awards",
    "per_agency_repeat_awards",
}:
    preview_nodes, preview_edges = awarded_supplier_path_graph(
        preview_nodes,
        preview_edges,
    )
with preview_graph:
    with st.container(border=True):
        st.markdown('<div class="analysis-preview-title">관계 그래프 미리보기</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="analysis-preview-caption">노드 {len(preview_nodes)}개 · 관계 {len(preview_edges)}개</div>',
            unsafe_allow_html=True,
        )
        components.html(
            relationship_graph_html(
                preview_nodes,
                preview_edges,
                max_bid_nodes=8,
                canvas_height=340,
                graph_mode=graph_view_mode,
            ),
            height=405,
            scrolling=False,
        )

preview_evidence_rows = [
    {
        "출처": _source_type_label(item.get("source_type")),
        "제목": item.get("title"),
        "설명": item.get("description"),
    }
    for item in (result.get("evidence") or [])[:8]
]
with preview_evidence:
    with st.container(border=True, height=470):
        st.markdown('<div class="analysis-preview-title">근거 데이터</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="analysis-preview-caption">분석에 사용된 공고·계약·기관 데이터입니다.</div>',
            unsafe_allow_html=True,
        )
        if preview_evidence_rows:
            st.dataframe(preview_evidence_rows, use_container_width=True, hide_index=True, height=350)
        else:
            st.info("표시할 근거 데이터가 없습니다.")

summary_tab, evidence_tab, graph_tab, ranking_tab, report_tab = st.tabs(
    ["분석 요약", "근거 데이터", "관계 그래프", "유사사업·경쟁업체", "보고서"]
)
with summary_tab:
    st.markdown(_display_answer(result.get("answer")))
    if search_metadata:
        st.caption(
                "검색 후보 · 벡터 {vector}건 · 키워드 {lexical}건 · 유사도 재정렬 {reranker}".format(
                vector=search_metadata.get("vector_candidates", 0),
                lexical=search_metadata.get("lexical_candidates", 0),
                reranker=reranker_display,
            )
        )
        if not search_metadata.get("reranker_used") and search_metadata.get("reranker_reason"):
            st.caption(f"유사도 재정렬 사유 · {search_metadata['reranker_reason']}")
    warnings = result.get("warnings") or []
    for warning in warnings:
        st.warning(warning)

with evidence_tab:
    evidence = result.get("evidence") or []
    if evidence:
        st.dataframe(
            [
                {
                    "출처": _source_type_label(item.get("source_type")),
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
    _render_relationship_graph(result, analysis_run_id)

with ranking_tab:
    rankings = result.get("rankings") or []
    similar = result.get("similar_bids") or []
    question_type = str(result.get("question_type") or "")
    question = str(result.get("question") or "")
    business_type_results = result.get("business_type_results") or {}
    selected_business_types = (result.get("filters") or {}).get("business_types") or ["용역", "물품", "공사"]
    tab_names = ["전체"] + [name for name in ("용역", "물품", "공사") if name in selected_business_types]
    category_tabs = st.tabs(tab_names)
    with category_tabs[0]:
        result_metrics = result.get("metrics") or {}
        _render_similar_and_rankings(
            question_type,
            rankings,
            similar,
            question,
            result_metrics.get("other_agency_business") or [],
            result_metrics.get("agency_results") or [],
            result_metrics.get("target_agency_ranking_mode"),
            result_metrics.get("bidder_only_rankings") or [],
        )
    for tab, business_type in zip(category_tabs[1:], tab_names[1:]):
        with tab:
            type_result = business_type_results.get(business_type) or {}
            type_metrics = type_result.get("metrics") or {}
            st.caption(f"{business_type} 사업만 대상으로 다시 검색하고 경쟁업체 순위를 산정한 결과입니다.")
            _render_similar_and_rankings(
                question_type,
                type_result.get("rankings") or [],
                type_result.get("similar_bids") or [],
                question,
                type_metrics.get("other_agency_business") or [],
                type_metrics.get("agency_results") or [],
                type_metrics.get("target_agency_ranking_mode"),
                type_metrics.get("bidder_only_rankings") or [],
            )
    if not business_type_results:
        st.caption("기존 분석 이력에는 업무구분별 결과가 없습니다. 새 질문 분석을 실행하면 용역·물품·공사별 결과가 생성됩니다.")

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
