from __future__ import annotations

import html
import json
import re
from collections import Counter, defaultdict
from typing import Any


NODE_COLORS = {
    "Agency": "#5f9567",
    "Supplier": "#cf819a",
    "BidNotice": "#d8a745",
    "Contract": "#a989c2",
    "Category": "#5d91bd",
    "Technology": "#d779c9",
    "Region": "#75a971",
    "BusinessType": "#4f8fc0",
    "ITDomain": "#7359ad",
    "Year": "#5c7f72",
}
NODE_LABELS = {
    "Agency": "기관",
    "BidNotice": "공고·사업",
    "Contract": "계약",
    "Supplier": "업체",
    "BusinessType": "업무구분",
    "ITDomain": "IT 분야",
    "Category": "세부분야",
    "Technology": "기술",
    "Region": "지역",
    "Year": "연도",
}
RELATIONSHIP_LABELS = {
    "ANNOUNCED_AS": "공고로 전환",
    "AWARDED_TO": "수주",
    "BELONGS_TO": "소속",
    "COMPETED_WITH": "경쟁",
    "COOPERATED_WITH": "협력",
    "DEMANDED": "수요",
    "DEMANDED_CONTRACT": "계약 수요",
    "DEMANDED_PRESPEC": "사전규격 수요",
    "IN_CATEGORY": "사업 분류",
    "IN_BUSINESS_TYPE": "업무구분",
    "IN_IT_DOMAIN": "IT 분야",
    "ISSUED": "발주",
    "ISSUED_OR_DEMANDED": "발주 또는 수요",
    "MAINTENANCE_PROJECT": "유지보수 사업",
    "PARTICIPATED_IN": "투찰 참여",
    "PLANS": "발주 계획",
    "PUBLISHED_PRESPEC": "사전규격 공개",
    "REQUIRES_TECH": "요구 기술",
    "RESULTED_IN": "계약 결과",
    "SIGNED": "계약 체결",
    "SIGNED_OR_DEMANDED": "계약 또는 수요",
    "USES_TECH": "사용 기술",
    "COMMON_AWARDEE": "공통 수주",
    "REPEAT_AWARDEE": "반복 수주",
    "SUPPLIED_AGENCY": "수행 기관",
    "SUPPLIER_PROJECT": "수주 사업",
    "PERFORMED_FOR": "수행 기관",
    "OBSERVED_IN_YEAR": "수행 연도",
    "OPERATES_IN_DOMAIN": "사업영역",
    "ACTIVE_IN_YEAR": "연도별 수행",
    "IN_YEAR": "수행 연도",
}

INTERNAL_ANALYSIS_PARAMETERS = {
    "business_type_results",
    "evidence",
    "filters",
    "graph_edges",
    "graph_nodes",
    "metrics",
    "other_agency_business",
    "other_agency_scope",
    "primary_scope",
    "question_type",
    "rankings",
    "rows",
    "similar_bids",
}

DEFAULT_PROCUREMENT_AGENCY_NAMES = (
    "국민건강보험공단",
    "국립공원공단",
    "대한석탄공사",
    "행정안전부 국립과학수사연구원",
    "건강보험심사평가원",
)


def hide_internal_parameter_markers(text: str) -> str:
    cleaned = text
    for parameter in INTERNAL_ANALYSIS_PARAMETERS:
        cleaned = re.sub(
            rf"\s*\(\s*`?\s*{re.escape(parameter)}\s*`?\s*\)",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    return re.sub(
        r"\s*\(\s*Similar\s+Bids\s*\)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )


def escape_markdown_tildes(text: str) -> str:
    """Keep year ranges such as 2023~2025 from rendering as strike-through."""
    return re.sub(r"(?<!\\)~", r"\\~", text or "")


def merge_other_agency_business_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge legacy rows split only by contract/demand agency role."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    roles_by_key: dict[tuple[str, str], set[str]] = defaultdict(set)
    titles_by_key: dict[tuple[str, str], list[str]] = defaultdict(list)

    for item in items:
        supplier_identity = str(item.get("supplier_key") or item.get("supplier_name") or "")
        agency_identity = str(item.get("agency_key") or item.get("agency_name") or "")
        key = (supplier_identity, agency_identity)
        if key not in merged:
            merged[key] = dict(item)
        else:
            merged[key]["contract_count"] = max(
                int(merged[key].get("contract_count") or 0),
                int(item.get("contract_count") or 0),
            )

        role = str(item.get("institution_role") or "")
        if "계약" in role:
            roles_by_key[key].add("계약기관")
        if "수요" in role:
            roles_by_key[key].add("수요기관")
        if role and not roles_by_key[key]:
            roles_by_key[key].add(role)

        for title in item.get("contract_titles") or []:
            title_text = str(title)
            if title_text and title_text not in titles_by_key[key]:
                titles_by_key[key].append(title_text)

    for key, item in merged.items():
        roles = roles_by_key[key]
        if {"계약기관", "수요기관"}.issubset(roles):
            item["institution_role"] = "계약·수요기관"
        elif roles:
            item["institution_role"] = next(iter(roles))
        else:
            item["institution_role"] = "미분류"
        item["contract_titles"] = titles_by_key[key]

    return list(merged.values())


PROPERTY_LABELS = {
    "bid_notice_no": "공고번호",
    "bid_notice_ord": "공고 차수",
    "agency_code": "기관 코드",
    "business_no": "사업자등록번호",
    "business_type": "업무 구분",
    "title": "사업명",
    "notice_date": "공고일",
    "contract_date": "계약일",
    "amount": "금액",
    "contract_amount": "계약 금액",
    "budget": "예산",
    "budget_amount": "예산 금액",
    "status": "상태",
    "is_it": "IT 사업",
    "it_domains": "IT 분야",
    "classification_basis": "분류 근거",
    "count": "관계 건수",
    "competition_count": "경쟁 건수",
    "cooperation_count": "협력 건수",
    "is_winner": "수주 여부",
}
LAYER_ORDER = ["Agency", "BidNotice", "Contract", "Supplier", "BusinessType", "ITDomain", "Year", "Technology", "Region", "Category"]
LAYER_CAPS = {"Agency": 8, "BidNotice": 18, "Contract": 10, "Supplier": 16, "BusinessType": 3, "ITDomain": 8, "Year": 6, "Category": 0, "Technology": 4, "Region": 4}

GRAPH_VIEW_MODES = {
    "common_supplier": {
        "title": "두 기관의 공통 수주업체",
        "core_button": "공통업체 보기",
        "all_button": "수주사업 펼치기",
        "hint": "처음에는 두 기관과 공통 수주업체를 보여주고, 펼치면 기관별 수주사업 경로를 표시합니다.",
    },
    "supplier_timeline": {
        "title": "업체의 기관·사업 관계와 시간 변화",
        "core_button": "연도 흐름 보기",
        "all_button": "수주사업 펼치기",
        "hint": "처음에는 업체의 거래기관·IT 분야·활동 연도를 요약하고, 펼치면 연도별 수주사업 경로를 표시합니다.",
    },
    "business_domain_pattern": {
        "title": "업체의 다분야 사업영역 패턴",
        "core_button": "분야 패턴 보기",
        "all_button": "수주사업 펼치기",
        "hint": "처음에는 업체와 연결된 IT 분야를 보여주고, 펼치면 각 분야를 연결하는 실제 수주사업을 표시합니다.",
    },
    "procurement_path": {
        "title": "기관·사업·수주업체 관계",
        "core_button": "핵심 보기",
        "all_button": "전체 보기",
        "hint": "전체 분석 관계를 표시합니다 · 핵심 보기로 축약하거나 노드 클릭으로 이웃을 강조할 수 있습니다",
    },
}


def result_graph_view_mode(result: dict[str, Any]) -> str:
    """Correct legacy saved runs whose single-agency graph mode was too narrow."""
    filters = result.get("filters") or {}
    mode = str(filters.get("graph_view_mode") or "procurement_path")
    if (
        str(result.get("question_type") or "") == "agency_relationship"
        and mode == "business_domain_pattern"
    ):
        question = re.sub(r"\s+", "", str(result.get("question") or "")).casefold()
        domain_keywords = (
            "it분야별",
            "분야별반복",
            "여러분야",
            "두개이상의it분야",
            "사업영역패턴",
            "다분야",
        )
        if not any(keyword in question for keyword in domain_keywords):
            return "procurement_path"
    return mode if mode in GRAPH_VIEW_MODES else "procurement_path"

QUESTION_TYPE_LABELS = {
    "agency_relationship": "기관 중심 사업관계",
    "supplier_expansion": "업체 사업영역 확장",
    "competition_landscape": "특정 사업 경쟁구도",
    "maintenance_relationship": "유지보수 경쟁·협력",
    "market_ecosystem": "신규사업 시장 생태계",
    "auto": "질문 의도 자동 판별",
}


def search_supplier_nodes(
    nodes: list[dict[str, Any]],
    keyword: str,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return connected supplier choices matching a user-entered keyword."""
    query = "".join(str(keyword or "").split()).casefold()
    if not query:
        return []
    matches = []
    for node in nodes:
        if node.get("label") != "Supplier":
            continue
        name = str(node.get("name") or node.get("id") or "")
        normalized_name = "".join(name.split()).casefold()
        if query in normalized_name:
            matches.append(node)
    return sorted(matches, key=lambda node: str(node.get("name") or ""))[: max(1, limit)]


def analysis_context_html(result: dict[str, Any]) -> str:
    """Render the interpreted question scope and actual execution stages."""
    filters = result.get("filters") or {}
    metrics = result.get("metrics") or {}
    metadata = result.get("search_metadata") or {}
    question_type = str(result.get("question_type") or "auto")

    entity_values: list[str] = []
    for value in (
        metrics.get("agency_name") or filters.get("agency_name"),
        metrics.get("supplier_name") or filters.get("supplier_name"),
    ):
        if value:
            entity_values.append(str(value))
    years = [filters.get("start_year"), filters.get("end_year")]
    if all(year is not None for year in years):
        entity_values.append(f"{years[0]}~{years[1]}년")
    entity_values.extend(str(value) for value in (filters.get("business_types") or []) if value)
    if filters.get("it_only"):
        entity_values.append("IT 사업")
    entity_values.extend(str(value) for value in (filters.get("it_categories") or []) if value)
    entity_values = list(dict.fromkeys(entity_values)) or ["질문에서 분석 대상 추출"]

    use_gds = any(
        key in metrics
        for key in ("gds_competition_centrality", "gds_cooperation_centrality")
    )
    exact_bid_lookup = metadata.get("search_mode") == "exact_bid_notice"
    plan = [
        f"공고번호 {metadata.get('exact_bid_notice_no')} 직접 조회"
        if exact_bid_lookup
        else "Neo4j 직접 근거 조회"
    ]
    if use_gds and not exact_bid_lookup:
        plan.append("GDS 네트워크 분석")
    plan.append("근거 기반 결과 해석")
    if not exact_bid_lookup:
        reference_count = len(result.get("similar_bids") or [])
        plan.append(f"유사사업 참고 목록 {reference_count}건")

    tags = "".join(f'<span class="analysis-tag">{html.escape(value)}</span>' for value in entity_values[:8])
    stages = '<i>→</i>'.join(f'<span>{html.escape(value)}</span>' for value in plan)
    intent = html.escape(QUESTION_TYPE_LABELS.get(question_type, "공공조달 관계분석"))
    return f"""
<div class="analysis-context-grid">
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">1</b>질문 의도 분류</div>
    <div class="analysis-tag-list"><span class="analysis-tag">{intent}</span><span class="analysis-tag">복합 관계질의</span></div>
  </div>
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">2</b>핵심 분석 대상</div>
    <div class="analysis-tag-list">{tags}</div>
  </div>
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">3</b>분석 실행 계획</div>
    <div class="analysis-plan">{stages}</div>
  </div>
</div>"""


def _visible_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    max_nodes: int = 60,
    max_edges: int = 160,
    priority_node_ids: set[str] | None = None,
    max_bid_nodes: int = 18,
    layer_caps: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_id = {str(node.get("id")): node for node in nodes if node.get("id") is not None}
    valid_edges = [edge for edge in edges if str(edge.get("source")) in by_id and str(edge.get("target")) in by_id]
    degree: Counter[str] = Counter()
    for edge in valid_edges:
        degree[str(edge.get("source"))] += 1
        degree[str(edge.get("target"))] += 1

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in nodes:
        grouped[str(node.get("label") or "Other")].append(node)

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    priority_node_ids = priority_node_ids or set()
    priority_neighbors = set(priority_node_ids)
    for edge in valid_edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in priority_node_ids:
            priority_neighbors.add(target)
        if target in priority_node_ids:
            priority_neighbors.add(source)
    caps = {**LAYER_CAPS, **(layer_caps or {})}
    labels = LAYER_ORDER + sorted(set(grouped) - set(LAYER_ORDER))
    for label in labels:
        candidates = sorted(
            grouped.get(label, []),
            key=lambda node: (
                str(node.get("id")) not in priority_neighbors,
                -degree[str(node.get("id"))],
                str(node.get("name") or node.get("id")),
            ),
        )
        cap = max_bid_nodes if label == "BidNotice" else caps.get(label, 4)
        for node in candidates[:cap]:
            node_id = str(node.get("id"))
            if node_id not in selected_ids and len(selected) < max_nodes:
                selected.append(node)
                selected_ids.add(node_id)

    visible_edges = [
        edge
        for edge in valid_edges
        if str(edge.get("source")) in selected_ids and str(edge.get("target")) in selected_ids
    ]
    visible_edges.sort(key=lambda edge: -(degree[str(edge.get("source"))] + degree[str(edge.get("target"))]))
    return selected, visible_edges[:max_edges]


def filter_relationship_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    business_type: str | None = None,
    supplier_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    node_by_id = {str(node.get("id")): node for node in nodes}
    work_labels = {"BidNotice", "Contract"}
    work_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if node.get("label") in work_labels
        and (
            not business_type
            or str((node.get("properties") or {}).get("business_type") or "") == business_type
        )
    }
    if business_type and not work_ids:
        type_ids = {
            node_id
            for node_id, node in node_by_id.items()
            if node.get("label") == "BusinessType" and str(node.get("name")) == business_type
        }
        for edge in edges:
            source, target = str(edge.get("source")), str(edge.get("target"))
            if source in type_ids and node_by_id.get(target, {}).get("label") in work_labels:
                work_ids.add(target)
            if target in type_ids and node_by_id.get(source, {}).get("label") in work_labels:
                work_ids.add(source)
    if not business_type:
        work_ids = {node_id for node_id, node in node_by_id.items() if node.get("label") in work_labels}

    if supplier_id:
        related_bids: set[str] = set()
        for edge in edges:
            source, target = str(edge.get("source")), str(edge.get("target"))
            if source == supplier_id and target in work_ids:
                related_bids.add(target)
            if target == supplier_id and source in work_ids:
                related_bids.add(source)
        work_ids = related_bids

    allowed_ids = set(work_ids)
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in work_ids:
            neighbor = node_by_id.get(target)
            if neighbor and (not supplier_id or neighbor.get("label") != "Supplier" or target == supplier_id):
                allowed_ids.add(target)
        if target in work_ids:
            neighbor = node_by_id.get(source)
            if neighbor and (not supplier_id or neighbor.get("label") != "Supplier" or source == supplier_id):
                allowed_ids.add(source)
    if supplier_id:
        allowed_ids.add(supplier_id)

    filtered_nodes = [node for node in nodes if str(node.get("id")) in allowed_ids]
    filtered_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) in allowed_ids and str(edge.get("target")) in allowed_ids
    ]
    return filtered_nodes, filtered_edges


def awarded_supplier_path_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep reciprocal agency-work-winner paths for ranked agency analyses."""
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id") is not None}
    work_labels = {"BidNotice", "Contract"}
    supplier_ids = {
        node_id for node_id, node in node_by_id.items() if node.get("label") == "Supplier"
    }
    award_edges = [
        edge
        for edge in edges
        if str(edge.get("relationship") or "") == "AWARDED_TO"
        and (
            (
                node_by_id.get(str(edge.get("source")), {}).get("label") in work_labels
                and str(edge.get("target")) in supplier_ids
            )
            or (
                node_by_id.get(str(edge.get("target")), {}).get("label") in work_labels
                and str(edge.get("source")) in supplier_ids
            )
        )
    ]
    if not award_edges:
        return nodes, edges

    awarded_work_ids: set[str] = set()
    awarded_supplier_ids: set[str] = set()
    for edge in award_edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if node_by_id[source].get("label") in work_labels:
            awarded_work_ids.add(source)
            awarded_supplier_ids.add(target)
        else:
            awarded_work_ids.add(target)
            awarded_supplier_ids.add(source)

    allowed_ids = set(awarded_work_ids) | awarded_supplier_ids
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in awarded_work_ids and node_by_id.get(target, {}).get("label") not in work_labels:
            allowed_ids.add(target)
        if target in awarded_work_ids and node_by_id.get(source, {}).get("label") not in work_labels:
            allowed_ids.add(source)

    filtered_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) in allowed_ids and str(edge.get("target")) in allowed_ids
    ]
    connected_ids = {
        str(edge.get(endpoint))
        for edge in filtered_edges
        for endpoint in ("source", "target")
    }
    filtered_nodes = [node for node in nodes if str(node.get("id")) in connected_ids]
    return filtered_nodes, filtered_edges


def scoped_agency_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    agency_names: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Remove co-procuring agencies that were not named in a scoped question."""
    def normalize(value: Any) -> str:
        return "".join(str(value or "").split()).casefold()

    node_by_id = {
        str(node.get("id")): node for node in nodes if node.get("id") is not None
    }
    normalized_scope = {
        normalize(name) for name in agency_names if normalize(name)
    }
    if not normalized_scope:
        return nodes, edges
    target_agency_ids = {
        str(node.get("id"))
        for node in nodes
        if node.get("label") == "Agency"
        and normalize(node.get("name")) in normalized_scope
    }
    if not target_agency_ids:
        return nodes, edges
    excluded_agency_ids = {
        str(node.get("id"))
        for node in nodes
        if node.get("label") == "Agency"
        and str(node.get("id")) not in target_agency_ids
    }
    work_labels = {"BidNotice", "Contract"}
    scoped_work_ids: set[str] = set()
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in target_agency_ids and node_by_id.get(target, {}).get("label") in work_labels:
            scoped_work_ids.add(target)
        if target in target_agency_ids and node_by_id.get(source, {}).get("label") in work_labels:
            scoped_work_ids.add(source)
    excluded_work_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if node.get("label") in work_labels and node_id not in scoped_work_ids
    }
    excluded_ids = excluded_agency_ids | excluded_work_ids
    filtered_nodes = [
        node for node in nodes if str(node.get("id")) not in excluded_ids
    ]
    filtered_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) not in excluded_ids
        and str(edge.get("target")) not in excluded_ids
    ]
    return filtered_nodes, filtered_edges


def _business_domain_pattern_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build mirrored, evidence-backed domain-project-supplier paths."""
    node_by_id = {str(node.get("id")): node for node in nodes}
    work_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") in {"BidNotice", "Contract"}
    }
    supplier_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "Supplier"
    }
    domain_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "ITDomain"
    }
    supplier_works: dict[str, set[str]] = defaultdict(set)
    work_domains: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        relationship = str(edge.get("relationship") or "")
        if relationship == "AWARDED_TO" and source in work_ids and target in supplier_ids:
            supplier_works[target].add(source)
        if relationship == "IN_IT_DOMAIN" and source in work_ids and target in domain_ids:
            work_domains[source].add(target)

    pattern_nodes: dict[str, dict[str, Any]] = {}
    pattern_edges: list[dict[str, Any]] = []
    for supplier_id in sorted(
        supplier_works,
        key=lambda item: str(node_by_id.get(item, {}).get("name") or item),
    ):
        domain_works: dict[str, set[str]] = defaultdict(set)
        for work_id in supplier_works[supplier_id]:
            for domain_id in work_domains.get(work_id, set()):
                domain_works[domain_id].add(work_id)
        distinct_works = set().union(*domain_works.values()) if domain_works else set()
        if len(domain_works) < 2 or len(distinct_works) < 2:
            continue

        supplier = dict(node_by_id[supplier_id])
        supplier_properties = dict(supplier.get("properties") or {})
        supplier_properties.update({"visual_column": 2, "visual_column_name": "업체"})
        supplier["properties"] = supplier_properties
        pattern_nodes[supplier_id] = supplier

        ordered_domains = sorted(
            domain_works,
            key=lambda domain_id: (
                -len(domain_works[domain_id]),
                str(node_by_id.get(domain_id, {}).get("name") or domain_id),
            ),
        )[:6]
        work_domain_frequency = Counter(
            work_id for works in domain_works.values() for work_id in works
        )
        representative_work_by_domain: dict[str, str] = {}
        used_work_ids: set[str] = set()
        for domain_id in ordered_domains:
            candidates = sorted(
                domain_works[domain_id],
                key=lambda work_id: (
                    work_domain_frequency[work_id],
                    str(node_by_id.get(work_id, {}).get("name") or work_id),
                ),
            )
            representative = next(
                (work_id for work_id in candidates if work_id not in used_work_ids),
                None,
            )
            if representative:
                representative_work_by_domain[domain_id] = representative
                used_work_ids.add(representative)
        ordered_domains = [
            domain_id
            for domain_id in ordered_domains
            if domain_id in representative_work_by_domain
        ]
        for domain_index, domain_id in enumerate(ordered_domains):
            side = "left" if domain_index % 2 == 0 else "right"
            domain_column = 0 if side == "left" else 4
            work_column = 1 if side == "left" else 3
            domain_clone_id = f"PatternDomain:{supplier_id}:{side}:{domain_id}"
            domain = dict(node_by_id[domain_id])
            domain["id"] = domain_clone_id
            domain_properties = dict(domain.get("properties") or {})
            domain_properties.update(
                {
                    "original_node_id": domain_id,
                    "visual_column": domain_column,
                    "visual_column_name": "IT 분야",
                }
            )
            domain["properties"] = domain_properties
            pattern_nodes[domain_clone_id] = domain

            selected_works = [representative_work_by_domain[domain_id]]
            for work_id in selected_works:
                work_clone_id = f"PatternWork:{supplier_id}:{domain_id}:{work_id}"
                work = dict(node_by_id[work_id])
                work["id"] = work_clone_id
                work_properties = dict(work.get("properties") or {})
                work_properties.update(
                    {
                        "original_node_id": work_id,
                        "visual_column": work_column,
                        "visual_column_name": "수주사업",
                    }
                )
                work["properties"] = work_properties
                pattern_nodes[work_clone_id] = work
                pattern_edges.append(
                    {
                        "source": work_clone_id,
                        "target": domain_clone_id,
                        "relationship": "IN_IT_DOMAIN",
                        "properties": {"pattern_path": True},
                    }
                )
                if side == "left":
                    pattern_edges.append(
                        {
                            "source": work_clone_id,
                            "target": supplier_id,
                            "relationship": "AWARDED_TO",
                            "properties": {"pattern_path": True},
                        }
                    )
                else:
                    pattern_edges.append(
                        {
                            "source": supplier_id,
                            "target": work_clone_id,
                            "relationship": "SUPPLIER_PROJECT",
                            "properties": {"pattern_path": True},
                        }
                    )

        summary_domain_ids = sorted(
            {
                str(edge.get("target"))
                for edge in edges
                if str(edge.get("source")) == supplier_id
                and str(edge.get("relationship") or "") == "OPERATES_IN_DOMAIN"
                and str(edge.get("target")) in domain_ids
            },
            key=lambda domain_id: str(node_by_id.get(domain_id, {}).get("name") or domain_id),
        )
        for index, domain_id in enumerate(summary_domain_ids):
            column = 0 if index % 2 == 0 else 4
            summary_id = f"PatternSummaryDomain:{supplier_id}:{domain_id}"
            domain = dict(node_by_id[domain_id])
            domain["id"] = summary_id
            properties = dict(domain.get("properties") or {})
            properties.update(
                {
                    "original_node_id": domain_id,
                    "visual_column": column,
                    "visual_column_name": "IT 분야",
                }
            )
            domain["properties"] = properties
            pattern_nodes[summary_id] = domain
            pattern_edges.append(
                {
                    "source": supplier_id,
                    "target": summary_id,
                    "relationship": "OPERATES_IN_DOMAIN",
                    "properties": {"summary": True},
                }
            )
    return list(pattern_nodes.values()), pattern_edges


def _supplier_timeline_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build supplier-project-agency/domain-year paths for timeline questions."""
    node_by_id = {str(node.get("id")): node for node in nodes}
    work_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") in {"BidNotice", "Contract"}
    }
    supplier_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "Supplier"
    }
    agency_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "Agency"
    }
    domain_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "ITDomain"
    }
    year_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if str(node.get("label") or "") == "Year"
    }
    work_suppliers: dict[str, set[str]] = defaultdict(set)
    work_agencies: dict[str, set[str]] = defaultdict(set)
    work_domains: dict[str, set[str]] = defaultdict(set)
    work_years: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        relationship = str(edge.get("relationship") or "")
        if relationship == "AWARDED_TO" and source in work_ids and target in supplier_ids:
            work_suppliers[source].add(target)
        if source in agency_ids and target in work_ids:
            work_agencies[target].add(source)
        if relationship == "IN_IT_DOMAIN" and source in work_ids and target in domain_ids:
            work_domains[source].add(target)
        if relationship == "IN_YEAR" and source in work_ids and target in year_ids:
            work_years[source].add(target)

    timeline_nodes: dict[str, dict[str, Any]] = {}
    timeline_edges: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_node(node_id: str, column: int, column_name: str) -> None:
        if node_id not in node_by_id:
            return
        node = dict(node_by_id[node_id])
        properties = dict(node.get("properties") or {})
        properties.update({"visual_column": column, "visual_column_name": column_name})
        node["properties"] = properties
        timeline_nodes[node_id] = node

    def add_edge(
        source: str,
        target: str,
        relationship: str,
        *,
        work_id: str | None = None,
    ) -> None:
        key = (source, target, relationship)
        existing = timeline_edges.get(key)
        work_ids = set(((existing or {}).get("properties") or {}).get("work_ids") or [])
        if work_id:
            work_ids.add(work_id)
        timeline_edges[key] = {
            "source": source,
            "target": target,
            "relationship": relationship,
            "properties": {
                "timeline_path": True,
                "work_ids": sorted(work_ids),
            },
        }

    ordered_works = sorted(
        (work_id for work_id in work_ids if work_suppliers.get(work_id)),
        key=lambda work_id: (
            str(
                (node_by_id.get(work_id, {}).get("properties") or {}).get("notice_date")
                or (node_by_id.get(work_id, {}).get("properties") or {}).get("contract_date")
                or ""
            ),
            str(node_by_id.get(work_id, {}).get("name") or work_id),
        ),
    )
    for work_id in ordered_works:
        add_node(work_id, 1, "수주사업")
        for supplier_id in work_suppliers[work_id]:
            add_node(supplier_id, 0, "업체")
            add_edge(supplier_id, work_id, "SUPPLIER_PROJECT")

        for agency_id in sorted(work_agencies.get(work_id, set())):
            add_node(agency_id, 2, "수행기관")
            add_edge(work_id, agency_id, "PERFORMED_FOR")
            for year_id in sorted(work_years.get(work_id, set())):
                add_node(year_id, 4, "연도")
                add_edge(agency_id, year_id, "OBSERVED_IN_YEAR", work_id=work_id)
        for domain_id in sorted(work_domains.get(work_id, set())):
            add_node(domain_id, 3, "IT 분야")
            add_edge(work_id, domain_id, "IN_IT_DOMAIN")
            for year_id in sorted(work_years.get(work_id, set())):
                add_node(year_id, 4, "연도")
                add_edge(domain_id, year_id, "OBSERVED_IN_YEAR", work_id=work_id)

    # Preserve the compact supplier/agency/domain/year overview. Detailed
    # project edges remain hidden until a supplier or the expanded view is used.
    summary_columns = {
        "Supplier": (0, "업체"),
        "Agency": (2, "수행기관"),
        "ITDomain": (3, "IT 분야"),
        "Year": (4, "연도"),
    }
    for edge in edges:
        properties = edge.get("properties") or {}
        if not properties.get("summary"):
            continue
        source, target = str(edge.get("source")), str(edge.get("target"))
        source_label = str(node_by_id.get(source, {}).get("label") or "")
        target_label = str(node_by_id.get(target, {}).get("label") or "")
        if source_label not in summary_columns or target_label not in summary_columns:
            continue
        add_node(source, *summary_columns[source_label])
        add_node(target, *summary_columns[target_label])
        timeline_edges[(source, target, str(edge.get("relationship") or ""))] = {
            **edge,
            "properties": dict(properties),
        }
    return list(timeline_nodes.values()), list(timeline_edges.values())


def graph_mode_relationships(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    graph_mode: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep only the node types that explain the selected exploration mode."""
    if graph_mode == "business_domain_pattern":
        return _business_domain_pattern_graph(nodes, edges)
    if graph_mode == "supplier_timeline":
        return _supplier_timeline_graph(nodes, edges)
    if graph_mode == "procurement_path":
        has_external_path = any(
            str((node.get("properties") or {}).get("visual_column_name") or "")
            in {"외부 수주사업", "다른 수행기관", "다른 수요기관"}
            for node in nodes
        )
        if has_external_path:
            allowed_labels = {"Agency", "BidNotice", "Contract", "Supplier"}
            allowed_ids = {
                str(node.get("id"))
                for node in nodes
                if node.get("label") in allowed_labels
                and not (
                    node.get("label") == "Agency"
                    and str((node.get("properties") or {}).get("visual_column")) == "4"
                    and str((node.get("properties") or {}).get("institution_role") or "")
                    == "계약기관"
                )
            }
            return (
                [node for node in nodes if str(node.get("id")) in allowed_ids],
                [
                    edge
                    for edge in edges
                    if str(edge.get("source")) in allowed_ids
                    and str(edge.get("target")) in allowed_ids
                    and not bool((edge.get("properties") or {}).get("summary"))
                ],
            )
        return nodes, [
            edge
            for edge in edges
            if not bool((edge.get("properties") or {}).get("summary"))
        ]
    allowed_labels_by_mode = {
        "common_supplier": {"Agency", "BidNotice", "Contract", "Supplier"},
    }
    allowed_labels = allowed_labels_by_mode.get(graph_mode)
    if not allowed_labels:
        return nodes, edges
    allowed_ids = {
        str(node.get("id"))
        for node in nodes
        if str(node.get("label") or "") in allowed_labels
    }
    filtered_nodes = [node for node in nodes if str(node.get("id")) in allowed_ids]
    filtered_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) in allowed_ids
        and str(edge.get("target")) in allowed_ids
    ]
    return filtered_nodes, filtered_edges


def relationship_graph_html(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    priority_node_ids: set[str] | None = None,
    max_bid_nodes: int = 18,
    canvas_height: int = 720,
    graph_mode: str = "procurement_path",
) -> str:
    graph_mode = graph_mode if graph_mode in GRAPH_VIEW_MODES else "procurement_path"
    nodes, edges = graph_mode_relationships(nodes, edges, graph_mode)
    mode_config = GRAPH_VIEW_MODES[graph_mode]
    compact = canvas_height <= 400
    tailored_mode = graph_mode != "procurement_path"
    default_view = "showCore" if compact or tailored_mode else "showAll"
    graph_hint = (
        "미리보기는 핵심 공고·업체만 표시합니다 · 상세 화면에서 전체 관계를 확인할 수 있습니다"
        if compact
        else mode_config["hint"]
    )
    initial_bid_limit = min(max_bid_nodes, 6 if compact else 10)
    initial, initial_edges = _visible_graph(
        nodes,
        edges,
        max_nodes=22 if compact else 34,
        max_edges=42 if compact else 80,
        priority_node_ids=priority_node_ids,
        max_bid_nodes=initial_bid_limit,
        layer_caps={"Agency": 4, "Contract": 6, "Supplier": 5, "BusinessType": 3, "ITDomain": 5, "Technology": 3, "Region": 2},
    )
    if not initial:
        return '<div style="padding:2rem;color:#68736d">표시할 관계 데이터가 없습니다.</div>'

    # Keep a larger client-side expansion pool while presenting only the core
    # projects and suppliers at first. This avoids another API request when a
    # user expands a node and keeps the initial graph readable.
    expansion_bid_limit = max(max_bid_nodes, 36 if compact else 80)
    expansion, expansion_edges = _visible_graph(
        nodes,
        edges,
        max_nodes=120 if compact else 240,
        max_edges=300 if compact else 700,
        priority_node_ids=priority_node_ids,
        max_bid_nodes=expansion_bid_limit,
        layer_caps={"Agency": 20, "Contract": 80, "Supplier": 80, "BusinessType": 3, "ITDomain": 12, "Year": 8, "Technology": 12, "Region": 8},
    )

    summary_edges = [
        edge
        for edge in expansion_edges
        if bool((edge.get("properties") or {}).get("summary"))
    ]
    if tailored_mode and summary_edges:
        summary_ids = {
            str(edge.get(endpoint))
            for edge in summary_edges
            for endpoint in ("source", "target")
        }
        initial = [node for node in expansion if str(node.get("id")) in summary_ids]
        initial_edges = summary_edges

    node_by_id = {str(node.get("id")): node for node in expansion}
    degree: Counter[str] = Counter()
    for edge in expansion_edges:
        degree[str(edge.get("source"))] += 1
        degree[str(edge.get("target"))] += 1

    agencies = [node for node in expansion if str(node.get("label")) == "Agency"]
    primary_agency_ids: set[str] = set()
    if agencies:
        priority_agencies = [node for node in agencies if str(node.get("id")) in (priority_node_ids or set())]
        if len(agencies) == 2 and not priority_agencies:
            primary_agency_ids = {str(node.get("id")) for node in agencies}
        else:
            primary = max(priority_agencies or agencies, key=lambda node: degree[str(node.get("id"))])
            primary_agency_ids = {str(primary.get("id"))}

    default_column_by_label = {
        "Agency": (0, "기관"),
        "BidNotice": (1, "공고·계약"),
        "Contract": (1, "공고·계약"),
        "Supplier": (2, "업체"),
        "BusinessType": (3, "업무구분"),
        "ITDomain": (4, "IT 분야"),
        "Year": (5, "연도"),
        "Technology": (6, "기술·분류"),
        "Category": (6, "기술·분류"),
        "Region": (6, "기술·분류"),
    }
    agency_order = sorted(
        (node for node in expansion if str(node.get("label")) == "Agency"),
        key=lambda node: str(node.get("name") or node.get("id")),
    )
    agency_columns = {
        str(node.get("id")): (0 if index % 2 == 0 else 4)
        for index, node in enumerate(agency_order)
    }
    work_agencies: dict[str, set[str]] = defaultdict(set)
    work_domains: dict[str, set[str]] = defaultdict(set)
    for edge in expansion_edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        source_label = str(node_by_id.get(source, {}).get("label") or "")
        target_label = str(node_by_id.get(target, {}).get("label") or "")
        if source_label == "Agency" and target_label in {"BidNotice", "Contract"}:
            work_agencies[target].add(source)
        if source_label in {"BidNotice", "Contract"} and target_label == "ITDomain":
            work_domains[source].add(target)
    domain_order = sorted(
        node_id for node_id, node in node_by_id.items() if str(node.get("label")) == "ITDomain"
    )
    domain_columns = {
        node_id: (0 if index % 2 == 0 else 4)
        for index, node_id in enumerate(domain_order)
    }

    def graph_column(node_id: str, label: str) -> tuple[int, str]:
        visual_properties = node_by_id.get(node_id, {}).get("properties") or {}
        if visual_properties.get("visual_column") is not None:
            visual_column_name = str(
                visual_properties.get("visual_column_name")
                or NODE_LABELS.get(label, label)
            )
            if (
                graph_mode == "procurement_path"
                and label == "Agency"
                and int(visual_properties["visual_column"]) == 4
            ):
                visual_column_name = "다른 수요기관"
            return (
                int(visual_properties["visual_column"]),
                visual_column_name,
            )
        if graph_mode == "common_supplier":
            if label == "Agency":
                column = agency_columns.get(node_id, 0)
                return column, "기관 A" if column == 0 else "기관 B"
            if label in {"BidNotice", "Contract"}:
                owner_columns = {
                    agency_columns.get(owner, 0) for owner in work_agencies.get(node_id, set())
                }
                column = 3 if 4 in owner_columns and 0 not in owner_columns else 1
                return column, "수주사업"
            if label == "Supplier":
                return 2, "공통 수주업체"
        elif graph_mode == "supplier_timeline":
            mapping = {
                "Supplier": (0, "업체"),
                "BidNotice": (1, "수주사업"),
                "Contract": (1, "수주사업"),
                "Agency": (2, "수행기관"),
                "ITDomain": (3, "IT 분야"),
                "Year": (4, "연도"),
            }
            if label in mapping:
                return mapping[label]
        elif graph_mode == "business_domain_pattern":
            if label == "ITDomain":
                column = domain_columns.get(node_id, 0)
                return column, "IT 분야"
            if label in {"BidNotice", "Contract"}:
                columns = {
                    domain_columns.get(domain, 0) for domain in work_domains.get(node_id, set())
                }
                column = 3 if 4 in columns and 0 not in columns else 1
                return column, "수주사업"
            if label == "Supplier":
                return 2, "업체"
        return default_column_by_label.get(label, (6, "기술·분류"))
    initial_ids = {str(node.get("id")) for node in initial}
    initial_edge_keys = {
        (str(edge.get("source")), str(edge.get("target")), str(edge.get("relationship") or ""))
        for edge in initial_edges
    }

    elements: list[dict[str, Any]] = []
    for node in expansion:
        node_id = str(node.get("id"))
        label = str(node.get("label") or "Other")
        name = str(node.get("name") or node_id)
        max_chars = 12 if compact else 16
        short_name = name if len(name) <= max_chars else f"{name[:max_chars - 1]}…"
        column, column_name = graph_column(node_id, label)
        classes = []
        if node_id in primary_agency_ids:
            classes.append("primary")
        if node_id not in initial_ids:
            classes.append("hidden")
        elements.append(
            {
                "data": {
                    "id": node_id,
                    "name": name,
                    "display_name": short_name,
                    "label": label,
                    "type_name": NODE_LABELS.get(label, label),
                    "color": NODE_COLORS.get(label, "#79a6bd"),
                    "degree": degree[node_id],
                    "column": column,
                    "column_name": column_name,
                    "properties": node.get("properties") or {},
                },
                "position": {"x": 0, "y": 0},
                "classes": " ".join(classes),
            }
        )
    visible_ids = {item["data"]["id"] for item in elements}
    relationship_options: set[str] = set()
    edge_strengths: list[float] = []
    for index, edge in enumerate(expansion_edges):
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source not in visible_ids or target not in visible_ids:
            continue
        relationship_code = str(edge.get("relationship") or "")
        relationship_name = RELATIONSHIP_LABELS.get(relationship_code, "관계")
        relationship_options.add(relationship_name)
        edge_key = (source, target, relationship_code)
        edge_properties = edge.get("properties") or {}
        raw_strength = next(
            (
                edge_properties.get(key)
                for key in ("count", "competition_count", "cooperation_count", "weight")
                if edge_properties.get(key) not in (None, "")
            ),
            1,
        )
        try:
            strength = max(1.0, min(float(raw_strength), 20.0))
        except (TypeError, ValueError):
            strength = 1.0
        edge_strengths.append(strength)
        elements.append(
            {
                "data": {
                    "id": f"edge-{index}",
                    "source": source,
                    "target": target,
                    "relationship": relationship_name,
                    "relationship_code": relationship_code,
                    "strength": strength,
                    "summary": bool(edge_properties.get("summary")),
                    "work_ids": list(edge_properties.get("work_ids") or []),
                },
                "classes": "" if edge_key in initial_edge_keys else "hidden",
            }
        )

    active_labels = [label for label in LAYER_ORDER if any(str(node.get("label")) == label for node in expansion)]
    legend = "".join(
        f'<span><i style="background:{NODE_COLORS.get(label, "#79a6bd")}"></i>{html.escape(NODE_LABELS.get(label, label))}</span>'
        for label in active_labels
    )
    elements_json = json.dumps(elements, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    property_labels_json = json.dumps(PROPERTY_LABELS, ensure_ascii=False)
    graph_mode_json = json.dumps(graph_mode, ensure_ascii=False)
    edge_width = (
        f"mapData(strength, 1, {max(edge_strengths):g}, 1.25, 4.2)"
        if edge_strengths and max(edge_strengths) > 1
        else 1.35
    )
    relationship_filter_options = '<option value="">전체 관계</option>' + "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in sorted(relationship_options)
    )
    return f"""
<div class="graph-shell">
  <div class="graph-toolbar">
    <div><b class="graph-mode-title">{html.escape(mode_config['title'])}</b><div class="legend">{legend}</div></div>
    <div class="buttons"><select id="relationshipFilter" title="관계 유형 필터">{relationship_filter_options}</select><button id="coreView" aria-pressed="true">{html.escape(mode_config['core_button'])}</button><button id="allView" aria-pressed="false">{html.escape(mode_config['all_button'])}</button><button id="zoomIn" title="확대">＋</button><button id="zoomOut" title="축소">－</button><button id="reset">초기화</button></div>
  </div>
  <div class="hint">{graph_hint}</div>
  <div class="graph-stage">
    <div id="columnHeadings" class="column-headings"></div>
    <div id="cy" role="img" aria-label="공공조달 관계 그래프"></div>
    <aside id="detailPanel" class="detail-panel">
      <div class="detail-head"><b>선택 노드 상세</b><button id="closeDetail" title="닫기">×</button></div>
      <div id="detailEmpty" class="detail-empty">기관·공고·계약·업체 노드를 선택하면 주요 연결과 속성을 확인할 수 있습니다.</div>
      <div id="detailContent" hidden>
        <span id="detailType" class="detail-type"></span>
        <h3 id="detailName"></h3>
        <div id="detailCount" class="detail-count"></div>
        <h4>주요 연결</h4><ul id="detailRelations"></ul>
        <h4>연결 대상</h4><ul id="detailNeighbors"></ul>
        <div id="detailProperties" class="detail-properties"></div>
      </div>
    </aside>
    <div id="nodeInfo" class="node-info">노드를 선택하면 업체·공고·계약·기관으로 이어지는 수주 경로를 확인할 수 있습니다.</div>
    <div id="loadError" class="load-error" hidden>동적 그래프 라이브러리를 불러오지 못했습니다. 네트워크 연결 후 새로고침해 주세요.</div>
  </div>
</div>
<style>
  .graph-shell{{background:#fff;border:1px solid #ddd8c8;border-radius:10px;font-family:Arial,'Malgun Gothic',sans-serif;overflow:hidden}}
  .graph-toolbar{{display:flex;justify-content:space-between;align-items:center;padding:9px 14px;border-bottom:1px solid #ece8dc;gap:12px}}
  .graph-mode-title{{display:block;font-size:13px;color:#253d35;margin-bottom:6px}}
  .legend{{display:flex;flex-wrap:wrap;gap:10px;font-size:12px;color:#46534d}} .legend span{{display:flex;align-items:center;gap:5px}} .legend i{{width:10px;height:10px;border-radius:3px}}
  .buttons{{white-space:nowrap;display:flex;align-items:center;gap:4px}} .buttons button,.buttons select{{border:1px solid #c9d2cd;background:#fff;border-radius:8px;padding:4px 9px;cursor:pointer;font-weight:700;color:#34443c;font-size:11px}}
  .buttons button:hover{{background:#eef6f3;border-color:#78a99a}}
  .buttons button[aria-pressed="true"]{{background:#176d5d;color:#fff;border-color:#176d5d}}
  .hint{{padding:6px 14px;background:#f6f7f3;color:#6b756f;font-size:12px}}
  .graph-stage{{position:relative;height:{canvas_height}px;background:radial-gradient(circle at 50% 45%,#fff 0,#fff 58%,#f7faf9 100%);overflow:hidden}}
  #cy{{position:absolute;left:0;right:0;top:34px;bottom:34px;cursor:grab}}
  .column-headings{{position:absolute;left:0;right:0;top:8px;height:25px;z-index:3;pointer-events:none}}
  .graph-stage.detail-open #cy,.graph-stage.detail-open .column-headings{{right:260px}}
  .column-headings span{{position:absolute;transform:translateX(-50%);font-size:12px;font-weight:800;color:#52625b;white-space:nowrap}}
  .node-info{{position:absolute;left:12px;right:12px;bottom:8px;z-index:4;padding:5px 9px;border-radius:8px;background:rgba(247,249,247,.94);color:#637169;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;border:1px solid #e5ebe7}}
  .detail-panel{{display:none;position:absolute;right:10px;top:10px;bottom:42px;width:226px;z-index:6;background:rgba(255,255,255,.97);border:1px solid #dce3ef;border-radius:12px;box-shadow:0 7px 24px rgba(40,55,80,.1);padding:12px;overflow:auto;color:#273348}}
  .detail-head{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #e8ebf2;padding-bottom:9px;margin-bottom:12px}} .detail-head button{{border:0;background:transparent;font-size:20px;color:#6c768a;cursor:pointer}}
  .detail-empty{{font-size:12px;line-height:1.65;color:#778196;padding:10px 2px}} .detail-type{{display:inline-block;border-radius:12px;padding:4px 8px;background:#f0edff;color:#6550a8;font-size:11px;font-weight:800}}
  .detail-panel h3{{font-size:15px;line-height:1.4;margin:9px 0}} .detail-panel h4{{font-size:12px;margin:15px 0 6px;color:#4b5870}} .detail-count{{font-size:12px;color:#6d778a}}
  .detail-panel ul{{list-style:none;padding:0;margin:0}} .detail-panel li{{font-size:11px;line-height:1.45;padding:5px 0;border-bottom:1px dashed #edf0f5}}
  .detail-properties{{display:flex;flex-wrap:wrap;gap:5px;margin-top:12px}} .detail-properties span{{font-size:10px;border:1px solid #ddd8fa;color:#6758a6;background:#faf9ff;border-radius:12px;padding:3px 7px}}
  .load-error{{position:absolute;inset:45% 16%;z-index:5;text-align:center;color:#a23b35;background:#fff3f1;border:1px solid #edc7c2;border-radius:10px;padding:14px}}
</style>
<script src="https://cdn.jsdelivr.net/npm/cytoscape@3.33.1/dist/cytoscape.min.js"></script>
<script>
(() => {{
  if(typeof cytoscape==='undefined'){{document.getElementById('loadError').hidden=false;return;}}
  const elements={elements_json};
  const graphMode={graph_mode_json};
  const compactMode={str(compact).lower()};
  const headingHost=document.getElementById('columnHeadings');
  const cy=cytoscape({{
    container:document.getElementById('cy'),elements,
    layout:{{name:'preset',fit:true,padding:{38 if compact else 54}}},
    minZoom:.3,maxZoom:2.8,boxSelectionEnabled:false,
    style:[
      {{selector:'node',style:{{'background-color':'data(color)','label':'data(display_name)','width':{50 if compact else 62},'height':{50 if compact else 62},'shape':'ellipse','font-size':{9 if compact else 10},'font-weight':700,'color':'#273348','text-wrap':'wrap','text-max-width':{58 if compact else 78},'text-valign':'center','text-halign':'center','border-width':3,'border-color':'#fff','text-outline-width':2,'text-outline-color':'#fff','overlay-opacity':0}}}},
      {{selector:'node[label = "BidNotice"], node[label = "Contract"]',style:{{'shape':'round-rectangle','width':{100 if compact else 150},'height':{36 if compact else 44},'text-max-width':{92 if compact else 138},'background-color':'#f2efff','border-color':'#cfc5f5','border-width':1.5,'color':'#493d85'}}}},
      {{selector:'node[label = "Supplier"]',style:{{'shape':'round-rectangle','width':{76 if compact else 104},'height':{40 if compact else 48},'text-max-width':{68 if compact else 94},'background-color':'#7960c4','color':'#fff','text-outline-width':0,'border-color':'#fff'}}}},
      {{selector:'node[label = "BusinessType"], node[label = "ITDomain"], node[label = "Year"], node[label = "Technology"], node[label = "Category"]',style:{{'shape':'round-rectangle','width':{70 if compact else 98},'height':{30 if compact else 36},'text-max-width':{64 if compact else 90},'border-width':1.5}}}},
      {{selector:'node.primary',style:{{'width':{76 if compact else 106},'height':{76 if compact else 106},'background-color':'#159b96','border-color':'#d7f5f2','border-width':7,'font-size':{10 if compact else 12},'color':'#fff','text-outline-width':0}}}},
      {{selector:'edge',style:{{'width':'{edge_width}','line-color':'#9aaeea','target-arrow-color':'#9aaeea','target-arrow-shape':'triangle','curve-style':'bezier','opacity':.48,'arrow-scale':.7,'overlay-opacity':0}}}},
      {{selector:'.hidden',style:{{'display':'none'}}}},
      {{selector:'.filtered',style:{{'display':'none'}}}},
      {{selector:'.faded',style:{{'opacity':.07}}}},
      {{selector:'node.focused',style:{{'border-color':'#124f40','border-width':5,'z-index':20}}}},
      {{selector:'edge.focused',style:{{'opacity':1,'width':3,'line-color':'#247c67','target-arrow-color':'#247c67','label':'data(relationship)','font-size':9,'color':'#17493d','text-background-color':'#fff','text-background-opacity':.92,'text-background-padding':3,'text-rotation':'autorotate','z-index':10}}}}
    ]
  }});
  const initialIds=new Set({json.dumps(sorted(initial_ids), ensure_ascii=False)});
  const initialEdgeIds=new Set({json.dumps([f"edge-{index}" for index, edge in enumerate(expansion_edges) if (str(edge.get('source')), str(edge.get('target')), str(edge.get('relationship') or '')) in initial_edge_keys], ensure_ascii=False)});
  const propertyLabels={property_labels_json};
  const info=document.getElementById('nodeInfo');
  const graphStage=document.querySelector('.graph-stage');
  const detailPanel=document.getElementById('detailPanel');
  const detailEmpty=document.getElementById('detailEmpty'),detailContent=document.getElementById('detailContent');
  const shown=()=>cy.elements().filter(ele=>!ele.hasClass('hidden')&&!ele.hasClass('filtered'));
  const arrangeVisible=()=>{{
    const nodes=cy.nodes().filter(node=>!node.hasClass('hidden')&&!node.hasClass('filtered'));
    const columns=[...new Set(nodes.map(node=>Number(node.data('column'))))].sort((a,b)=>a-b);
    const width=Math.max(700,cy.width()),height=Math.max(250,cy.height()-18);
    const horizontalPadding={55 if compact else 90};
    headingHost.innerHTML='';
    columns.forEach((column,index)=>{{
      const columnNodes=nodes.filter(node=>Number(node.data('column'))===column).sort((a,b)=>Number(b.data('degree'))-Number(a.data('degree'))||String(a.data('name')).localeCompare(String(b.data('name'))));
      const x=columns.length===1
        ? width/2
        : horizontalPadding+index*(width-horizontalPadding*2)/(columns.length-1);
      const heading=document.createElement('span');heading.textContent=columnNodes[0]?.data('column_name')||'';heading.style.left=`${{x/width*100}}%`;headingHost.appendChild(heading);
      columnNodes.forEach((node,row)=>node.position({{x,y:44+(row+1)*(height-72)/(columnNodes.length+1)}}));
    }});
  }};
  const fitShown=()=>{{arrangeVisible();cy.animate({{fit:{{eles:shown(),padding:{34 if compact else 48}}},duration:220}});}};
  const clearFocus=()=>{{cy.elements().removeClass('faded focused');info.textContent='노드를 선택하면 숨겨진 수주 경로를 확장하고 관련 기관·사업·업체를 강조합니다.';}};
  const closeDetails=()=>{{detailContent.hidden=true;detailEmpty.hidden=false;detailPanel.style.display='none';graphStage.classList.remove('detail-open');}};
  const timelineNodeNeighborhood=node=>{{
    const label=node.data('label');
    const isWork=target=>target.data('label')==='BidNotice'||target.data('label')==='Contract';
    const relationEdges=code=>cy.edges().filter(edge=>edge.data('relationship_code')===code&&edge.data('summary')!==true);
    const supplierEdges=relationEdges('SUPPLIER_PROJECT');
    const agencyEdges=relationEdges('PERFORMED_FOR');
    const domainEdges=relationEdges('IN_IT_DOMAIN');
    const observedEdges=relationEdges('OBSERVED_IN_YEAR');
    let workNodes=cy.collection();
    if(isWork(node)){{
      workNodes=workNodes.union(node);
    }} else if(label==='Supplier'){{
      workNodes=supplierEdges.filter(edge=>edge.source().id()===node.id()).targets().filter(target=>isWork(target));
    }} else if(label==='Agency'){{
      workNodes=agencyEdges.filter(edge=>edge.target().id()===node.id()).sources();
    }} else if(label==='ITDomain'){{
      workNodes=domainEdges.filter(edge=>edge.target().id()===node.id()).sources();
    }} else if(label==='Year'){{
      const yearWorkIds=new Set();
      observedEdges.filter(edge=>edge.target().id()===node.id()).forEach(edge=>(edge.data('work_ids')||[]).forEach(workId=>yearWorkIds.add(String(workId))));
      workNodes=cy.nodes().filter(target=>yearWorkIds.has(target.id()));
    }}
    const workIds=new Set(workNodes.map(work=>work.id()));
    const pathSupplierEdges=supplierEdges.filter(edge=>workIds.has(edge.target().id()));
    const pathAgencyEdges=agencyEdges.filter(edge=>workIds.has(edge.source().id()));
    const pathDomainEdges=domainEdges.filter(edge=>workIds.has(edge.source().id()));
    const pathObservedEdges=observedEdges.filter(edge=>(edge.data('work_ids')||[]).some(workId=>workIds.has(String(workId))));
    const focusEdges=cy.collection().union(pathSupplierEdges).union(pathAgencyEdges).union(pathDomainEdges).union(pathObservedEdges);
    const focusNodes=focusEdges.connectedNodes().union(workNodes).union(node);
    return focusNodes.union(focusEdges);
  }};
  const procurementPathNeighborhood=node=>{{
    const label=node.data('label');
    let allowedLabels=null,terminalLabels=new Set(),maxDepth=1;
    if(graphMode==='business_domain_pattern'){{
      if(label==='Supplier'){{allowedLabels=new Set(['BidNotice','Contract','ITDomain']);terminalLabels=new Set(['ITDomain']);maxDepth=3;}}
      else if(label==='ITDomain'){{allowedLabels=new Set(['BidNotice','Contract','Supplier']);terminalLabels=new Set(['Supplier']);maxDepth=3;}}
      else if(label==='BidNotice'||label==='Contract'){{allowedLabels=new Set(['ITDomain','BidNotice','Contract','Supplier']);terminalLabels=new Set(['ITDomain','Supplier']);maxDepth=3;}}
    }} else if(graphMode==='supplier_timeline'){{
      const timelineLabels=['BidNotice','Contract','Agency','ITDomain','Year','Supplier'];
      if(label==='Supplier'){{allowedLabels=new Set(timelineLabels);terminalLabels=new Set(['Year']);maxDepth=3;}}
      else if(label==='Year'){{allowedLabels=new Set(timelineLabels);terminalLabels=new Set(['Supplier']);maxDepth=3;}}
      else if(label==='Agency'||label==='ITDomain'){{allowedLabels=new Set(timelineLabels);terminalLabels=new Set(['Year','Supplier']);maxDepth=3;}}
      else if(label==='BidNotice'||label==='Contract'){{allowedLabels=new Set(timelineLabels);terminalLabels=new Set(['Year','Supplier']);maxDepth=2;}}
    }} else {{
      if(label==='Supplier'){{allowedLabels=new Set(['BidNotice','Contract','Agency']);terminalLabels=new Set(['Agency']);maxDepth=3;}}
      else if(label==='Agency'){{allowedLabels=new Set(['BidNotice','Contract','Supplier']);terminalLabels=new Set(['Supplier']);maxDepth=3;}}
      else if(label==='BidNotice'||label==='Contract'){{allowedLabels=new Set(['Agency','BidNotice','Contract','Supplier']);terminalLabels=new Set(['Agency','Supplier']);maxDepth=3;}}
    }}
    if(!allowedLabels)return node.closedNeighborhood();
    let focusNodes=cy.collection().union(node),frontier=cy.collection().union(node);
    for(let depth=0;depth<maxDepth;depth++){{
      const expandable=frontier.filter(item=>!terminalLabels.has(item.data('label')));
      const next=expandable.neighborhood('node').filter(item=>allowedLabels.has(item.data('label'))).difference(focusNodes);
      if(next.length===0)break;
      focusNodes=focusNodes.union(next);frontier=next;
    }}
    return focusNodes.union(focusNodes.edgesWith(focusNodes));
  }};
  cy.on('tap','node',event=>{{
    const node=event.target;
    const exactTimelineFocus=graphMode==='supplier_timeline';
    if(graphMode!=='procurement_path'){{
      cy.elements().addClass('hidden');
    }}
    const neighborhood=exactTimelineFocus?timelineNodeNeighborhood(node):procurementPathNeighborhood(node),focusNodes=neighborhood.nodes();
    neighborhood.removeClass('hidden');
    if(!exactTimelineFocus)neighborhood.nodes().connectedEdges().filter(edge=>!edge.source().hasClass('hidden')&&!edge.target().hasClass('hidden')).removeClass('hidden');
    arrangeVisible();
    cy.elements().removeClass('focused').addClass('faded');neighborhood.removeClass('faded').addClass('focused');
    const relations=node.connectedEdges().map(edge=>edge.data('relationship')).filter(Boolean);
    const relationText=[...new Set(relations)].slice(0,4).join(' · ');
    info.textContent=`${{node.data('type_name')}} · ${{node.data('name')}} · 수주 경로 ${{Math.max(0,focusNodes.length-1)}}개 노드${{relationText?' · '+relationText:''}}`;
    detailEmpty.hidden=true;detailContent.hidden=false;
    if(!compactMode){{detailPanel.style.display='block';graphStage.classList.add('detail-open');requestAnimationFrame(()=>{{cy.resize();fitShown();}});}}
    document.getElementById('detailType').textContent=node.data('type_name');
    document.getElementById('detailName').textContent=node.data('name');
    document.getElementById('detailCount').textContent=`수주 경로 ${{Math.max(0,focusNodes.length-1)}}개 노드`;
    const relationCounts={{}};node.connectedEdges().forEach(edge=>{{const key=edge.data('relationship')||'관계';relationCounts[key]=(relationCounts[key]||0)+1;}});
    const relationList=document.getElementById('detailRelations');relationList.innerHTML='';Object.entries(relationCounts).slice(0,6).forEach(([name,count])=>{{const li=document.createElement('li');li.textContent=`${{name}} · ${{count}}건`;relationList.appendChild(li);}});
    const selectedLabel=node.data('label');
    const targetPriority=target=>selectedLabel==='Supplier'&&target.data('label')==='Agency'?0:selectedLabel==='Agency'&&target.data('label')==='Supplier'?0:['Agency','Supplier'].includes(target.data('label'))?1:2;
    const connectedTargets=focusNodes.filter(target=>target.id()!==node.id()).toArray().sort((a,b)=>targetPriority(a)-targetPriority(b)||String(a.data('name')).localeCompare(String(b.data('name')))).slice(0,8);
    const neighborList=document.getElementById('detailNeighbors');neighborList.innerHTML='';connectedTargets.forEach(neighbor=>{{const li=document.createElement('li');li.textContent=`${{neighbor.data('type_name')}} · ${{neighbor.data('name')}}`;neighborList.appendChild(li);}});
    const propertyHost=document.getElementById('detailProperties');propertyHost.innerHTML='';const properties=node.data('properties')||{{}};Object.entries(properties).filter(([key,value])=>propertyLabels[key]&&value!==null&&value!==''&&typeof value!=='object').slice(0,6).forEach(([key,value])=>{{const tag=document.createElement('span');const readable=value===true?'예':value===false?'아니오':String(value).slice(0,28);tag.textContent=`${{propertyLabels[key]}} · ${{readable}}`;propertyHost.appendChild(tag);}});
  }});
  cy.on('tap',event=>{{if(event.target===cy)clearFocus();}});
  const setViewButtons=core=>{{document.getElementById('coreView').setAttribute('aria-pressed',String(core));document.getElementById('allView').setAttribute('aria-pressed',String(!core));}};
  const showCore=()=>{{closeDetails();clearFocus();setViewButtons(true);cy.elements().addClass('hidden');cy.nodes().filter(node=>initialIds.has(node.id())).removeClass('hidden');cy.edges().filter(edge=>initialEdgeIds.has(edge.id())).removeClass('hidden');document.getElementById('relationshipFilter').value='';cy.elements().removeClass('filtered');fitShown();}};
  const showAll=()=>{{closeDetails();clearFocus();setViewButtons(false);cy.elements().removeClass('hidden filtered');if(graphMode!=='procurement_path')cy.edges().filter(edge=>edge.data('summary')===true).addClass('hidden');document.getElementById('relationshipFilter').value='';fitShown();}};
  document.getElementById('relationshipFilter').onchange=event=>{{
    const relation=event.target.value;cy.elements().removeClass('filtered');
    if(relation){{cy.edges().filter(edge=>edge.data('relationship')!==relation).addClass('filtered');cy.nodes().forEach(node=>{{if(node.connectedEdges().filter(edge=>!edge.hasClass('hidden')&&!edge.hasClass('filtered')).length===0)node.addClass('filtered');}});}}
    fitShown();
  }};
  document.getElementById('coreView').onclick=showCore;
  document.getElementById('allView').onclick=showAll;
  document.getElementById('closeDetail').onclick=()=>{{closeDetails();clearFocus();requestAnimationFrame(()=>{{cy.resize();{default_view}();}});}};
  document.getElementById('zoomIn').onclick=()=>cy.zoom({{level:Math.min(2.8,cy.zoom()*1.2),renderedPosition:{{x:cy.width()/2,y:cy.height()/2}}}});
  document.getElementById('zoomOut').onclick=()=>cy.zoom({{level:Math.max(.3,cy.zoom()*.82),renderedPosition:{{x:cy.width()/2,y:cy.height()/2}}}});
  document.getElementById('reset').onclick={default_view};
  let resizeTimer;
  const resizeAndFit=()=>{{
    clearTimeout(resizeTimer);
    resizeTimer=setTimeout(()=>{{
      if(document.getElementById('cy').clientWidth>0){{cy.resize();fitShown();}}
    }},90);
  }};
  if(typeof ResizeObserver!=='undefined'){{
    const graphResizeObserver=new ResizeObserver(resizeAndFit);
    graphResizeObserver.observe(document.getElementById('cy'));
  }}
  window.addEventListener('resize',resizeAndFit);
  cy.ready(()=>requestAnimationFrame(()=>{{{default_view}();}}));
}})();
</script>"""
