from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import re
from typing import Any

from app.config import settings
from app.procurement_analysis_schemas import (
    ProcurementAnalysisRequest,
    ProcurementAnalysisResponse,
    ProcurementQuestionType,
)
from app.services.procurement_gds_service import ProcurementGdsError, ProcurementGdsService
from app.services.procurement_graph_client import ProcurementGraphClient, ProcurementGraphError
from app.services.procurement_hybrid_search_service import ProcurementHybridSearchService
from app.services.procurement_normalization import normalized_name


class ProcurementAnalysisError(RuntimeError):
    pass


QUESTION_TYPE_INFO = [
    {
        "code": ProcurementQuestionType.AGENCY_RELATIONSHIP,
        "name": "기관 중심 사업관계",
        "description": "기관의 발주 분야, 반복 수주업체와 타 기관 수행 관계를 분석합니다.",
        "required_filters": ["agency_name"],
    },
    {
        "code": ProcurementQuestionType.SUPPLIER_EXPANSION,
        "name": "업체 사업영역 확장",
        "description": "업체의 기관·분야·기술 변화와 신규 거래기관을 분석합니다.",
        "required_filters": ["supplier_name"],
    },
    {
        "code": ProcurementQuestionType.COMPETITION_LANDSCAPE,
        "name": "특정 사업 경쟁구도",
        "description": "유사사업의 참여·수주 빈도로 경쟁 가능성이 높은 업체를 분석합니다.",
        "required_filters": [],
    },
    {
        "code": ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
        "name": "유지보수 경쟁·협력",
        "description": "현재 유지보수 사업자와 우리 회사의 경쟁·협력 관계를 분석합니다.",
        "required_filters": ["agency_name"],
    },
    {
        "code": ProcurementQuestionType.MARKET_ECOSYSTEM,
        "name": "신규사업 시장 생태계",
        "description": "유사사업에서 기관·업체·기술로 이어지는 전체 관계망을 분석합니다.",
        "required_filters": [],
    },
]


def classify_question(
    question: str,
    requested_type: ProcurementQuestionType,
) -> ProcurementQuestionType:
    if requested_type != ProcurementQuestionType.AUTO:
        return requested_type
    text = (question or "").replace(" ", "")
    # An explicitly named supplier followed across projects/years is a supplier
    # timeline question even when the sentence also names one or more agencies.
    supplier_timeline_keywords = (
        "연도별로보여",
        "연도별수주",
        "수행분야가어떻게달라",
        "기관과IT분야를연결",
        "업체를따라",
    )
    if any(keyword.casefold() in text.casefold() for keyword in supplier_timeline_keywords):
        return ProcurementQuestionType.SUPPLIER_EXPANSION
    rules = (
        (ProcurementQuestionType.MAINTENANCE_RELATIONSHIP, ("유지보수", "통합유지", "운영사업자")),
        (ProcurementQuestionType.MARKET_ECOSYSTEM, ("생태계", "전체관계", "연결돼", "연결되어")),
        (ProcurementQuestionType.COMPETITION_LANDSCAPE, ("경쟁구도", "경쟁가능", "유사사업", "비슷한사업")),
        (
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
            (
                "기관중심",
                "주로발주",
                "반복해서수주",
                "반복수주업체",
                "반복수주",
                "다른공공기관에서수행",
                "타공공기관에서수행",
                "수주건수상위",
                "상위업체를선정",
            ),
        ),
        (
            ProcurementQuestionType.SUPPLIER_EXPANSION,
            ("사업영역", "사업을넓", "확장", "새롭게거래", "특정업체"),
        ),
    )
    for question_type, keywords in rules:
        if any(keyword in text for keyword in keywords):
            return question_type
    return ProcurementQuestionType.COMPETITION_LANDSCAPE


def explicit_top_k(question: str) -> int | None:
    """Return a Top-N limit only when the natural-language question states one."""
    patterns = (
        r"\btop\s*(\d{1,2})(?!\d)",
        r"상위\s*(\d{1,2})\s*(?:개|곳|개사|위)?",
        r"(\d{1,2})\s*(?:개|곳|개사|위)\s*까지만",
    )
    for pattern in patterns:
        match = re.search(pattern, question or "", flags=re.IGNORECASE)
        if match:
            return max(3, min(30, int(match.group(1))))
    return None


def requested_top_k(question: str, default: int) -> int:
    """Honor an explicit Top-N instruction written in the natural-language question."""
    requested = explicit_top_k(question)
    if requested is not None:
        return requested
    return default


def requests_other_agency_scope(question: str) -> bool:
    """Return whether the question explicitly asks for suppliers' external agencies."""
    text = (question or "").replace(" ", "")
    return any(
        keyword in text
        for keyword in (
            "다른공공기관",
            "다른기관",
            "타공공기관",
            "타기관",
            "외부기관",
            "거래한기관",
            "거래기관",
            "새롭게거래",
            "신규거래",
        )
    )


def requested_year_range(question: str) -> tuple[int, int] | None:
    """Extract an explicit year or year range from a natural-language question."""
    text = question or ""
    match = re.search(
        r"(?<!\d)(20\d{2})\s*년?\s*(?:부터|~|〜|～|-|–|—)\s*(20\d{2})\s*년?\s*(?:까지)?",
        text,
    )
    if match:
        start_year, end_year = int(match.group(1)), int(match.group(2))
        return (start_year, end_year) if start_year <= end_year else None

    # A single explicit year is a closed one-year analysis period. Previously
    # questions such as "2025년 반복 수주업체" silently fell back to the
    # configured 2022-2025 default and mixed older awards into the result.
    single_year = re.search(r"(?<!\d)(20\d{2})\s*년(?:도)?(?!\s*(?:부터|~|〜|～|-|–|—))", text)
    if single_year:
        year = int(single_year.group(1))
        return year, year
    return None


def requested_subject_name(question: str) -> str | None:
    """Extract the institution/company placed before an explicit period or '최근'."""
    match = re.match(
        r"\s*[\"'“‘]?(.{2,80}?)(?:은|는|이|가)\s*(?=20\d{2}\s*년|최근|지난)",
        question or "",
    )
    if not match:
        return None
    name = match.group(1).strip(" \t\r\n\"'“”‘’.,")
    return name or None


def requested_bid_notice_no(question: str) -> str | None:
    """Extract an explicitly labelled bid notice number from the question."""
    match = re.search(
        r"(?:입찰\s*)?공고\s*번호\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9-]{7,30})",
        question or "",
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else None


def graph_view_mode(
    question: str,
    question_type: ProcurementQuestionType,
    agency_names: list[str],
    *,
    exact_bid_notice_no: str | None = None,
) -> str:
    """Choose a graph exploration shape from the question's analytical intent."""
    if exact_bid_notice_no:
        return "procurement_path"
    if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION:
        return "supplier_timeline"

    normalized = re.sub(r"\s+", "", question or "").casefold()
    domain_keywords = (
        "it분야별",
        "분야별반복",
        "여러분야",
        "두개이상의it분야",
        "사업영역패턴",
        "다분야",
    )
    common_keywords = (
        "공통업체",
        "공통수주업체",
        "두기관모두",
        "양기관모두",
        "모든기관에서수주",
    )
    if any(keyword in normalized for keyword in domain_keywords):
        return "business_domain_pattern"
    if any(keyword in normalized for keyword in common_keywords):
        return "common_supplier"
    if question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP:
        return "common_supplier" if len(agency_names) > 1 else "procurement_path"
    return "procurement_path"


def _node_id(label: str, key: Any) -> str:
    return f"{label}:{key}"


class ResultBuilder:
    def __init__(self):
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.evidence: list[dict[str, Any]] = []
        self.rankings: list[dict[str, Any]] = []
        self.metrics: dict[str, Any] = {}

    def node(self, label: str, key: Any, name: str | None, **properties: Any) -> str | None:
        if key in (None, ""):
            return None
        node_id = _node_id(label, key)
        self.nodes[node_id] = {
            "id": node_id,
            "label": label,
            "name": name or str(key),
            "properties": {key: value for key, value in properties.items() if value is not None},
        }
        return node_id

    def edge(
        self,
        source: str | None,
        target: str | None,
        relationship: str,
        **properties: Any,
    ) -> None:
        if not source or not target:
            return
        key = (source, target, relationship)
        self.edges[key] = {
            "source": source,
            "target": target,
            "relationship": relationship,
            "properties": {key: value for key, value in properties.items() if value is not None},
        }

    def evidence_item(
        self,
        source_type: str,
        source_id: Any,
        title: str | None,
        description: str = "",
        score: float | None = None,
        **properties: Any,
    ) -> None:
        if source_id in (None, "") or len(self.evidence) >= 50:
            return
        self.evidence.append(
            {
                "source_type": source_type,
                "source_id": str(source_id),
                "title": title or str(source_id),
                "description": description,
                "score": score,
                "properties": {key: value for key, value in properties.items() if value is not None},
            }
        )

    def ranking(self, items: list[tuple[str, str, float, dict[str, Any]]]) -> None:
        self.rankings = [
            {
                "rank": rank,
                "key": key,
                "name": name,
                "score": round(float(score), 6),
                "metrics": metrics,
            }
            for rank, (key, name, score, metrics) in enumerate(items, start=1)
        ]


def _augment_graph_view(builder: ResultBuilder, mode: str) -> None:
    """Add truthful aggregate edges used only by the graph's folded view."""
    if mode not in {"common_supplier", "supplier_timeline", "business_domain_pattern"}:
        return

    labels = {
        node_id: str(node.get("label") or "")
        for node_id, node in builder.nodes.items()
    }
    work_ids = {
        node_id for node_id, label in labels.items() if label in {"BidNotice", "Contract"}
    }
    supplier_ids = {node_id for node_id, label in labels.items() if label == "Supplier"}
    agency_ids = {node_id for node_id, label in labels.items() if label == "Agency"}
    domain_ids = {node_id for node_id, label in labels.items() if label == "ITDomain"}

    work_suppliers: dict[str, set[str]] = defaultdict(set)
    work_agencies: dict[str, set[str]] = defaultdict(set)
    work_domains: dict[str, set[str]] = defaultdict(set)
    for edge in list(builder.edges.values()):
        source, target = str(edge.get("source")), str(edge.get("target"))
        relationship = str(edge.get("relationship") or "")
        if relationship == "AWARDED_TO" and source in work_ids and target in supplier_ids:
            work_suppliers[source].add(target)
        if source in agency_ids and target in work_ids:
            work_agencies[target].add(source)
        if source in work_ids and target in domain_ids and relationship == "IN_IT_DOMAIN":
            work_domains[source].add(target)

    agency_supplier_projects: dict[tuple[str, str], set[str]] = defaultdict(set)
    supplier_domain_projects: dict[tuple[str, str], set[str]] = defaultdict(set)
    supplier_year_projects: dict[tuple[str, str], set[str]] = defaultdict(set)
    for work_id in work_ids:
        for supplier_id in work_suppliers.get(work_id, set()):
            for agency_id in work_agencies.get(work_id, set()):
                agency_supplier_projects[(agency_id, supplier_id)].add(work_id)
            for domain_id in work_domains.get(work_id, set()):
                supplier_domain_projects[(supplier_id, domain_id)].add(work_id)

            properties = builder.nodes.get(work_id, {}).get("properties") or {}
            date_value = properties.get("contract_date") or properties.get("notice_date")
            year_match = re.match(r"(20\d{2})", str(date_value or ""))
            if mode == "supplier_timeline" and year_match:
                year = year_match.group(1)
                year_node = builder.node("Year", year, f"{year}년")
                builder.edge(work_id, year_node, "IN_YEAR")
                if year_node:
                    supplier_year_projects[(supplier_id, year_node)].add(work_id)

    for (agency_id, supplier_id), projects in agency_supplier_projects.items():
        if mode == "supplier_timeline":
            builder.edge(
                supplier_id,
                agency_id,
                "SUPPLIED_AGENCY",
                count=len(projects),
                summary=True,
            )
        else:
            builder.edge(
                agency_id,
                supplier_id,
                "COMMON_AWARDEE" if mode == "common_supplier" else "REPEAT_AWARDEE",
                count=len(projects),
                summary=True,
            )
    for (supplier_id, domain_id), projects in supplier_domain_projects.items():
        builder.edge(
            supplier_id,
            domain_id,
            "OPERATES_IN_DOMAIN",
            count=len(projects),
            summary=True,
        )
    for (supplier_id, year_id), projects in supplier_year_projects.items():
        builder.edge(
            supplier_id,
            year_id,
            "ACTIVE_IN_YEAR",
            count=len(projects),
            summary=True,
        )


class ProcurementQuestionAnalysisService:
    def __init__(self, graph: ProcurementGraphClient):
        self.graph = graph
        self.search_service = ProcurementHybridSearchService(graph)
        self.gds_service = ProcurementGdsService(graph)

    def analyze(self, request: ProcurementAnalysisRequest) -> ProcurementAnalysisResponse:
        effective_top_k = requested_top_k(request.question, request.top_k)
        question_type = classify_question(request.question, request.question_type)
        exact_bid_notice_no = requested_bid_notice_no(request.question)
        request_updates: dict[str, Any] = {}
        if effective_top_k != request.top_k:
            request_updates["top_k"] = effective_top_k
        explicit_period = requested_year_range(request.question)
        if explicit_period:
            request_updates.update(
                {"start_year": explicit_period[0], "end_year": explicit_period[1]}
            )
        if request_updates:
            request = request.model_copy(update=request_updates)

        agency_question_types = {
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
            ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
            ProcurementQuestionType.COMPETITION_LANDSCAPE,
            ProcurementQuestionType.MARKET_ECOSYSTEM,
        }
        explicit_subject = requested_subject_name(request.question)
        agency_names: list[str] = []
        if question_type in agency_question_types:
            # Prefer the canonical graph entity mentioned anywhere in the question.
            # This also resolves shortened names such as "국립과학수사연구원" to
            # "행정안전부 국립과학수사연구원" without institution-specific aliases.
            if (
                explicit_subject
                or not request.agency_name
                or question_type
                in {
                    ProcurementQuestionType.COMPETITION_LANDSCAPE,
                    ProcurementQuestionType.MARKET_ECOSYSTEM,
                }
            ):
                agency_names = self._resolve_entity_names("Agency", request.question)
            if not agency_names and explicit_subject:
                agency_names = [explicit_subject]
            elif not agency_names and request.agency_name:
                agency_names = [request.agency_name]
        if not agency_names:
            agency_names = [settings.procurement_target_agency_name]
        if len(agency_names) > 1 and question_type in {
            ProcurementQuestionType.COMPETITION_LANDSCAPE,
            ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
            ProcurementQuestionType.MARKET_ECOSYSTEM,
        }:
            # 여러 기관이 명시된 질문은 표현에 경쟁·협력·생태계가 포함돼도
            # 각 기관의 후보를 섞지 않고 모든 기관의 공통 수주업체를 우선한다.
            question_type = ProcurementQuestionType.AGENCY_RELATIONSHIP
        agency_name = agency_names[0]
        agency_display_name = " · ".join(agency_names)

        supplier_name = request.supplier_name
        if not supplier_name and question_type == ProcurementQuestionType.SUPPLIER_EXPANSION:
            supplier_name = self._resolve_entity_name("Supplier", request.question)
        if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION and not supplier_name:
            raise ProcurementAnalysisError(
                "업체 사업영역 확장 분석에는 분석할 업체명이 필요합니다. 질문에 업체명을 명시하세요."
            )
        supplier_agency_names: list[str] = []
        if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION:
            collected_agency_names = [
                name.strip()
                for name in settings.procurement_analysis_agency_names.split(",")
                if name.strip()
            ]
            explicit_supplier_agencies = self._resolve_entity_names(
                "Agency", request.question
            )
            if explicit_supplier_agencies:
                collected_by_normalized_name = {
                    normalized_name(name): name for name in collected_agency_names
                }
                out_of_scope_agencies = [
                    name
                    for name in explicit_supplier_agencies
                    if normalized_name(name) not in collected_by_normalized_name
                ]
                if out_of_scope_agencies:
                    raise ProcurementAnalysisError(
                        "업체 분석은 수집 대상 5개 기관 범위에서만 지원합니다: "
                        + ", ".join(collected_agency_names)
                    )
                supplier_agency_names = [
                    collected_by_normalized_name[normalized_name(name)]
                    for name in explicit_supplier_agencies
                ]
            else:
                supplier_agency_names = collected_agency_names
        selected_graph_view = graph_view_mode(
            request.question,
            question_type,
            agency_names,
            exact_bid_notice_no=exact_bid_notice_no,
        )
        warnings: list[str] = []
        similar_bids: list[dict[str, Any]] = []
        search_metadata: dict[str, Any] = {
            "vector_candidates": 0,
            "lexical_candidates": 0,
            "fusion": "reciprocal_rank_fusion",
            "reranker_used": False,
            "reranker_status": "no_candidates",
            "reranker_reason": "재정렬할 유사사업 검색 후보가 없습니다.",
        }
        reranker_statuses: list[tuple[str, str]] = []
        search_by_business_type: dict[str, list[dict[str, Any]]] = {}
        hit_by_key: dict[str, dict[str, Any]] = {}
        for business_type in ([] if exact_bid_notice_no else request.business_types):
            try:
                type_hits, type_metadata = self.search_service.search(
                    request.question,
                    start_year=request.start_year,
                    end_year=request.end_year,
                    business_types=[business_type],
                    it_only=request.it_only,
                    it_categories=request.it_categories,
                    limit=request.top_k,
                    use_reranker=True,
                )
                search_by_business_type[business_type] = type_hits
                search_metadata["vector_candidates"] += int(type_metadata.get("vector_candidates") or 0)
                search_metadata["lexical_candidates"] += int(type_metadata.get("lexical_candidates") or 0)
                search_metadata["reranker_used"] = bool(
                    search_metadata["reranker_used"] or type_metadata.get("reranker_used")
                )
                reranker_statuses.append(
                    (
                        str(type_metadata.get("reranker_status") or "no_candidates"),
                        str(type_metadata.get("reranker_reason") or ""),
                    )
                )
                warnings.extend(
                    f"{business_type} 유사사업 검색: {warning}"
                    for warning in (type_metadata.get("warnings") or [])
                )
                for hit in type_hits:
                    key = str(hit.get("bid_key") or "")
                    previous = hit_by_key.get(key)
                    if key and (previous is None or float(hit.get("final_score") or 0) > float(previous.get("final_score") or 0)):
                        hit_by_key[key] = hit
            except Exception as exc:
                search_by_business_type[business_type] = []
                reranker_statuses.append(("error", str(exc)))
                warnings.append(f"{business_type} 유사사업 검색 제외: {exc}")
        similar_bids = sorted(
            hit_by_key.values(),
            key=lambda item: float(item.get("final_score") or 0),
            reverse=True,
        )[: request.top_k]
        if search_metadata["reranker_used"]:
            search_metadata["reranker_status"] = "applied"
            search_metadata["reranker_reason"] = ""
        else:
            status_priority = ("error", "no_scores", "disabled", "no_candidates", "not_requested")
            selected_status = next(
                (status for status in status_priority if any(item[0] == status for item in reranker_statuses)),
                "no_candidates",
            )
            selected_reason = next(
                (reason for status, reason in reranker_statuses if status == selected_status and reason),
                "재정렬할 유사사업 검색 후보가 없습니다.",
            )
            search_metadata["reranker_status"] = selected_status
            search_metadata["reranker_reason"] = selected_reason
        if exact_bid_notice_no:
            search_metadata.update(
                {
                    "search_mode": "exact_bid_notice",
                    "exact_bid_notice_no": exact_bid_notice_no,
                    "reranker_status": "not_requested",
                    "reranker_reason": "공고번호 직접 조회에는 유사도 재정렬을 사용하지 않습니다.",
                }
            )
        else:
            search_metadata["similar_results_usage"] = "display_only"

        builder = ResultBuilder()
        try:
            if exact_bid_notice_no:
                self._exact_bid_award_network(builder, request, exact_bid_notice_no)
            elif question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP:
                self._agency_relationship(
                    builder,
                    request,
                    agency_names,
                    common_only=selected_graph_view == "common_supplier",
                )
            elif question_type == ProcurementQuestionType.SUPPLIER_EXPANSION:
                self._supplier_expansion(
                    builder,
                    request,
                    supplier_name,
                    agency_names=supplier_agency_names,
                )
            elif question_type == ProcurementQuestionType.MAINTENANCE_RELATIONSHIP:
                self._maintenance_relationship(builder, request, agency_name)
            else:
                # 유사사업은 화면의 참고 목록에만 제공하며 분석 근거·순위·그래프를
                # 생성하는 데 사용하지 않는다.
                pass
            _augment_graph_view(builder, selected_graph_view)
        except ProcurementGraphError as exc:
            raise ProcurementAnalysisError(f"관계분석 쿼리 실패: {exc}") from exc

        business_type_results: dict[str, dict[str, Any]] = {}
        for business_type in ([] if exact_bid_notice_no else request.business_types):
            type_hits = search_by_business_type.get(business_type, [])
            type_builder = ResultBuilder()
            type_request = request.model_copy(update={"business_types": [business_type]})
            try:
                if question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP:
                    self._agency_relationship(
                        type_builder,
                        type_request,
                        agency_names,
                        common_only=selected_graph_view == "common_supplier",
                    )
                elif question_type == ProcurementQuestionType.SUPPLIER_EXPANSION:
                    self._supplier_expansion(
                        type_builder,
                        type_request,
                        supplier_name,
                        agency_names=supplier_agency_names,
                    )
                elif question_type == ProcurementQuestionType.MAINTENANCE_RELATIONSHIP:
                    self._maintenance_relationship(type_builder, type_request, agency_name)
                else:
                    # 업무구분별 유사사업도 참고 목록으로만 보존한다.
                    pass
            except ProcurementGraphError as exc:
                warnings.append(f"{business_type} 업무구분 분석 제외: {exc}")
            business_type_results[business_type] = {
                "similar_bids": type_hits,
                "rankings": type_builder.rankings,
                "metrics": type_builder.metrics,
            }

        if not exact_bid_notice_no and builder.evidence and request.use_gds and question_type in {
            ProcurementQuestionType.COMPETITION_LANDSCAPE,
            ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
            ProcurementQuestionType.MARKET_ECOSYSTEM,
        }:
            try:
                gds_rows = self.gds_service.supplier_centrality(
                    relationship_type="COMPETED_WITH",
                    limit=request.top_k,
                    business_types=request.business_types,
                    start_year=request.start_year,
                    end_year=request.end_year,
                    it_only=request.it_only,
                    it_categories=request.it_categories,
                )
                builder.metrics["gds_competition_centrality"] = gds_rows
                builder.metrics["gds_scope"] = "IT 필터 범위" if request.it_only or request.it_categories else "선택 분석 범위"
            except ProcurementGdsError as exc:
                warnings.append(f"GDS 경쟁 중심성 제외: {exc}")
            if question_type in {
                ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
                ProcurementQuestionType.MARKET_ECOSYSTEM,
            }:
                try:
                    cooperation_rows = self.gds_service.supplier_centrality(
                        relationship_type="COOPERATED_WITH",
                        limit=request.top_k,
                        business_types=request.business_types,
                        start_year=request.start_year,
                        end_year=request.end_year,
                        it_only=request.it_only,
                        it_categories=request.it_categories,
                    )
                    builder.metrics["gds_cooperation_centrality"] = cooperation_rows
                except ProcurementGdsError as exc:
                    warnings.append(f"GDS 협력 중심성 제외: {exc}")

        filters = {
            "agency_name": (
                agency_display_name
                if question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP
                else agency_name
                if question_type == ProcurementQuestionType.MAINTENANCE_RELATIONSHIP
                else " · ".join(supplier_agency_names)
                if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION
                and supplier_agency_names
                else request.agency_name
            ),
            "supplier_name": supplier_name if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION else request.supplier_name,
            "start_year": request.start_year,
            "end_year": request.end_year,
            "business_types": request.business_types,
            "it_only": request.it_only,
            "it_categories": request.it_categories,
            "bid_notice_no": exact_bid_notice_no,
            "graph_view_mode": selected_graph_view,
            "agency_names": (
                agency_names
                if question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP
                else supplier_agency_names
                if question_type == ProcurementQuestionType.SUPPLIER_EXPANSION
                else [agency_name]
                if question_type == ProcurementQuestionType.MAINTENANCE_RELATIONSHIP
                else []
            ),
        }
        answer = self._fallback_answer(question_type, builder)
        if request.generate_summary and builder.evidence:
            try:
                answer = self._generate_answer(
                    request.question,
                    question_type,
                    filters,
                    builder,
                )
            except RuntimeError as exc:
                warnings.append(f"자연어 요약 제외: {exc}")

        return ProcurementAnalysisResponse(
            question=request.question,
            question_type=question_type,
            answer=answer,
            generated_at=datetime.now(timezone.utc),
            filters=filters,
            metrics=builder.metrics,
            rankings=builder.rankings,
            evidence=builder.evidence,
            graph_nodes=list(builder.nodes.values()),
            graph_edges=list(builder.edges.values()),
            similar_bids=similar_bids,
            business_type_results=business_type_results,
            search_metadata=search_metadata,
            warnings=warnings,
        )

    @staticmethod
    def _default_supplier_name() -> str:
        names = [name.strip() for name in settings.procurement_tracked_supplier_names.split(",")]
        return names[0] if names else ""

    def _resolve_entity_name(self, label: str, question: str) -> str | None:
        names = self._resolve_entity_names(label, question)
        return names[0] if names else None

    def _resolve_entity_names(self, label: str, question: str) -> list[str]:
        if label not in {"Agency", "Supplier"}:
            raise ValueError(f"지원하지 않는 엔터티 라벨입니다: {label}")
        rows = self.graph.run(
            f"""
            MATCH (entity:{label})
            WHERE entity.name IS NOT NULL
              AND size(coalesce(entity.normalized_name, '')) >= 3
              AND (
                  toLower($question) CONTAINS toLower(entity.name)
                  OR $normalized_question CONTAINS toLower(entity.normalized_name)
                  OR any(
                      token IN split(
                          replace(replace(replace(replace(entity.name, '(', ' '), ')', ' '), '·', ' '), '-', ' '),
                          ' '
                      )
                      WHERE size(token) >= 3
                        AND $normalized_question CONTAINS toLower(token)
                  )
              )
            WITH entity,
                 CASE
                     WHEN toLower($question) CONTAINS toLower(entity.name) THEN 3
                     WHEN $normalized_question CONTAINS toLower(entity.normalized_name) THEN 2
                     ELSE 1
                 END AS match_score
            RETURN entity.name AS matched_name, match_score
            ORDER BY match_score DESC, size(coalesce(entity.normalized_name, entity.name)) DESC
            LIMIT 20
            """,
            {
                "question": question,
                "normalized_question": normalized_name(question),
            },
        )
        strong_matches = [
            row for row in rows
            if row.get("matched_name") and int(row.get("match_score") or 0) >= 2
        ]
        selected = strong_matches or rows[:1]
        return list(
            dict.fromkeys(
                str(row["matched_name"])
                for row in selected
                if row.get("matched_name")
            )
        )

    @staticmethod
    def _base_params(request: ProcurementAnalysisRequest) -> dict[str, Any]:
        return {
            "start_date": f"{request.start_year:04d}-01-01",
            "end_date": f"{request.end_year:04d}-12-31",
            "business_types": request.business_types,
            "it_only": request.it_only,
            "it_categories": request.it_categories,
            # The PoC data set currently contains only a few thousand records.  A
            # 100-row cap made an analysis covering four years silently inspect
            # only the latest records and produced misleading supplier ranks.
            "row_limit": max(10_000, request.top_k * 100),
        }

    def _agency_relationship(
        self,
        builder: ResultBuilder,
        request: ProcurementAnalysisRequest,
        agency_name: str | list[str],
        *,
        common_only: bool | None = None,
    ) -> None:
        agency_names = [agency_name] if isinstance(agency_name, str) else agency_name
        if common_only is None:
            common_only = len(agency_names) > 1
        rows = self.graph.run(
            """
            MATCH (agency:Agency)
            WHERE any(requested_name IN $agency_names WHERE
                toLower(agency.name) = toLower(requested_name)
                OR agency.source_code = requested_name
                OR agency.agency_code = requested_name
            )
            WITH collect(DISTINCT agency) AS agencies
            UNWIND agencies AS agency
            CALL (agency) {
                MATCH (agency)-[:ISSUED|DEMANDED]->(metric_bid:BidNotice)
                WHERE metric_bid.business_type IN $business_types
                  AND (NOT $it_only OR coalesce(metric_bid.is_it, false))
                  AND (
                      size($it_categories) = 0
                      OR any(it IN coalesce(metric_bid.it_categories, []) WHERE it IN $it_categories)
                  )
                  AND metric_bid.notice_date IS NOT NULL
                  AND left(toString(metric_bid.notice_date), 10) >= $start_date
                  AND left(toString(metric_bid.notice_date), 10) <= $end_date
                OPTIONAL MATCH (participant:Supplier)-[:PARTICIPATED_IN]->(metric_bid)
                RETURN count(DISTINCT metric_bid) AS analyzed_bid_total,
                       count(DISTINCT participant) AS participant_supplier_count
            }
            CALL (agency) {
                OPTIONAL MATCH (agency)-[:SIGNED|DEMANDED_CONTRACT]->(metric_contract:Contract)
                WHERE metric_contract.business_type IN $business_types
                  AND (NOT $it_only OR coalesce(metric_contract.is_it, false))
                  AND (
                      size($it_categories) = 0
                      OR any(it IN coalesce(metric_contract.it_categories, []) WHERE it IN $it_categories)
                  )
                  AND metric_contract.contract_date IS NOT NULL
                  AND left(toString(metric_contract.contract_date), 10) >= $start_date
                  AND left(toString(metric_contract.contract_date), 10) <= $end_date
                RETURN count(DISTINCT metric_contract) AS analyzed_contract_count
            }
            OPTIONAL MATCH (agency)-[:ISSUED|DEMANDED]->(bid:BidNotice)
            WHERE bid.business_type IN $business_types
              AND (NOT $it_only OR coalesce(bid.is_it, false))
              AND (size($it_categories) = 0 OR any(it IN coalesce(bid.it_categories, []) WHERE it IN $it_categories))
              AND bid.notice_date IS NOT NULL
              AND left(toString(bid.notice_date), 10) >= $start_date
              AND left(toString(bid.notice_date), 10) <= $end_date
            OPTIONAL MATCH (bid)-[:IN_CATEGORY]->(category:Category)
            OPTIONAL MATCH (bid)-[:RESULTED_IN]->(contract:Contract)-[:AWARDED_TO]->(supplier:Supplier)
            OPTIONAL MATCH (direct_winner:Supplier)-[winner_participation:PARTICIPATED_IN]->(bid)
            WHERE coalesce(winner_participation.is_winner, false)
            RETURN agency.agency_code AS agency_key, agency.name AS agency_name,
                   analyzed_bid_total, analyzed_contract_count, participant_supplier_count,
                   bid.bid_key AS bid_key, bid.bid_notice_no AS bid_notice_no,
                   bid.title AS bid_title, bid.business_type AS business_type,
                   coalesce(bid.is_it, false) AS is_it,
                   coalesce(bid.it_categories, []) AS it_categories,
                   toString(bid.notice_date) AS notice_date,
                   collect(DISTINCT category.name) AS categories,
                   collect(DISTINCT {key: supplier.supplier_key, name: supplier.name}) AS suppliers,
                    collect(DISTINCT {
                        key: supplier.supplier_key,
                        name: supplier.name,
                        contract_key: contract.contract_key
                    }) AS awards,
                    collect(DISTINCT {
                        key: direct_winner.supplier_key,
                        name: direct_winner.name,
                        contract_key: contract.contract_key
                    }) AS direct_awards
            ORDER BY notice_date DESC
            LIMIT $row_limit
            """,
            {**self._base_params(request), "agency_names": agency_names},
        )
        supplier_counts_by_agency: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
        supplier_projects: dict[tuple[str, tuple[str, str]], set[str]] = defaultdict(set)
        supplier_bid_nodes: dict[tuple[str, tuple[str, str]], set[str]] = defaultdict(set)
        category_counts: Counter[str] = Counter()
        it_category_counts: Counter[str] = Counter()
        agency_keys: list[str] = []
        matched_agency_names: list[str] = []
        agency_info: dict[str, dict[str, Any]] = {}
        seen_bid_keys: set[tuple[str, str]] = set()
        seen_supplier_contracts: set[tuple[str, str, str]] = set()
        analyzed_bid_count = 0
        for row in rows:
            agency_key = row.get("agency_key")
            matched_agency_name = row.get("agency_name")
            agency_identity = str(agency_key or matched_agency_name or "미분류기관")
            if agency_key and str(agency_key) not in agency_keys:
                agency_keys.append(str(agency_key))
            if matched_agency_name and str(matched_agency_name) not in matched_agency_names:
                matched_agency_names.append(str(matched_agency_name))
            agency_info[agency_identity] = {
                "agency_key": agency_key,
                "agency_name": matched_agency_name or agency_identity,
                "bid_count": int(row.get("analyzed_bid_total") or 0),
                "contract_count": int(row.get("analyzed_contract_count") or 0),
                "participant_supplier_count": int(row.get("participant_supplier_count") or 0),
            }
            agency_node = builder.node("Agency", agency_key, matched_agency_name)
            if not row.get("bid_key"):
                continue
            bid_node = builder.node(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                notice_date=row.get("notice_date"),
                business_type=row.get("business_type"),
                is_it=bool(row.get("is_it")),
                it_categories=row.get("it_categories") or [],
            )
            builder.edge(agency_node, bid_node, "ISSUED_OR_DEMANDED")
            bid_key = str(row.get("bid_key"))
            bid_identity = (agency_identity, bid_key)
            if bid_identity in seen_bid_keys:
                continue
            seen_bid_keys.add(bid_identity)
            analyzed_bid_count += 1
            business_type = row.get("business_type")
            if business_type:
                type_node = builder.node("BusinessType", business_type, business_type)
                builder.edge(bid_node, type_node, "IN_BUSINESS_TYPE")
            for it_category in row.get("it_categories") or []:
                it_category_counts[it_category] += 1
                domain_node = builder.node("ITDomain", it_category, it_category)
                builder.edge(bid_node, domain_node, "IN_IT_DOMAIN")
            categories = [value for value in (row.get("categories") or []) if value]
            for category in categories:
                category_counts[category] += 1
                category_node = builder.node("Category", category, category)
                builder.edge(bid_node, category_node, "IN_CATEGORY")
            direct_awards = [
                supplier
                for supplier in (row.get("direct_awards") or [])
                if supplier and supplier.get("key")
            ]
            contract_awards = [
                supplier
                for supplier in (row.get("awards") or row.get("suppliers") or [])
                if supplier and supplier.get("key")
            ]
            awards = direct_awards or contract_awards
            for supplier in awards:
                if not supplier or not supplier.get("key"):
                    continue
                award_identity = (
                    agency_identity,
                    str(supplier["key"]),
                    str(supplier.get("contract_key") or row.get("bid_key")),
                )
                if award_identity in seen_supplier_contracts:
                    continue
                seen_supplier_contracts.add(award_identity)
                key = (supplier["key"], supplier.get("name") or supplier["key"])
                supplier_counts_by_agency[agency_identity][key] += 1
                if row.get("bid_title"):
                    supplier_projects[(agency_identity, key)].add(str(row["bid_title"]))
                if bid_node:
                    supplier_bid_nodes[(agency_identity, key)].add(bid_node)
            builder.evidence_item(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                f"{row.get('notice_date') or '-'} · {row.get('business_type') or '-'}",
                bid_notice_no=row.get("bid_notice_no"),
                categories=categories,
            )
        graph_top_k = explicit_top_k(request.question)
        agency_results: list[dict[str, Any]] = []
        flattened_rankings: list[dict[str, Any]] = []
        ranked_supplier_keys: list[str] = []
        for agency_identity, info in agency_info.items():
            supplier_counts = supplier_counts_by_agency[agency_identity]
            ranked = [
                (
                    key,
                    name,
                    count,
                    {
                        "agency_key": info["agency_key"],
                        "agency_name": info["agency_name"],
                        "award_count": count,
                        "project_titles": sorted(
                            supplier_projects[(agency_identity, (key, name))]
                        ),
                    },
                )
                for (key, name), count in supplier_counts.most_common()
                if count > 1
            ][: request.top_k]
            agency_rankings = [
                {
                    "rank": rank,
                    "key": key,
                    "name": name,
                    "score": round(float(score), 6),
                    "metrics": metrics,
                }
                for rank, (key, name, score, metrics) in enumerate(ranked, start=1)
            ]
            agency_results.append(
                {
                    **info,
                    "repeat_award_suppliers": sum(
                        1 for count in supplier_counts.values() if count > 1
                    ),
                    # 공통업체 질문에서만 기관별 순위를 대체 결과로 숨긴다.
                    "rankings": agency_rankings if not common_only else [],
                }
            )

        common_supplier_count = 0
        ranking_mode = (
            "per_agency_repeat_awards"
            if len(agency_info) > 1 and not common_only
            else "single_agency_repeat_awards"
        )
        if len(agency_info) > 1 and common_only:
            ranking_mode = "common_suppliers_across_all_agencies"
            supplier_keys_by_agency = [
                {str(key) for key, _ in supplier_counts_by_agency[agency_identity]}
                for agency_identity in agency_info
            ]
            common_supplier_keys = (
                set.intersection(*supplier_keys_by_agency)
                if supplier_keys_by_agency
                else set()
            )
            common_supplier_count = len(common_supplier_keys)
            common_ranked: list[tuple[str, str, int, dict[str, Any]]] = []
            for supplier_key in common_supplier_keys:
                agency_awards: list[dict[str, Any]] = []
                all_project_titles: set[str] = set()
                supplier_name = supplier_key
                total_award_count = 0
                for agency_identity, info in agency_info.items():
                    matching_key = next(
                        (
                            key
                            for key in supplier_counts_by_agency[agency_identity]
                            if str(key[0]) == supplier_key
                        ),
                        None,
                    )
                    if matching_key is None:
                        continue
                    supplier_name = matching_key[1] or supplier_name
                    award_count = supplier_counts_by_agency[agency_identity][matching_key]
                    project_titles = sorted(
                        supplier_projects[(agency_identity, matching_key)]
                    )
                    total_award_count += award_count
                    all_project_titles.update(project_titles)
                    agency_awards.append(
                        {
                            "agency_key": info["agency_key"],
                            "agency_name": info["agency_name"],
                            "award_count": award_count,
                            "project_titles": project_titles,
                        }
                    )
                common_ranked.append(
                    (
                        supplier_key,
                        supplier_name,
                        total_award_count,
                        {
                            "award_count": total_award_count,
                            "agency_count": len(agency_awards),
                            "agency_awards": agency_awards,
                            "project_titles": sorted(all_project_titles),
                        },
                    )
                )
            common_ranked.sort(key=lambda item: (-item[2], item[1], item[0]))
            ranked_for_response = common_ranked[: request.top_k]
            flattened_rankings = [
                {
                    "rank": rank,
                    "key": key,
                    "name": name,
                    "score": round(float(score), 6),
                    "metrics": metrics,
                }
                for rank, (key, name, score, metrics) in enumerate(
                    ranked_for_response, start=1
                )
            ]
            ranked_supplier_keys = [str(key) for key, _, _, _ in ranked_for_response]

            graph_common_keys = common_ranked
            if graph_top_k is not None:
                graph_common_keys = graph_common_keys[:graph_top_k]
            common_bid_node_ids: set[str] = set()
            for supplier_key, supplier_name, _, _ in graph_common_keys:
                supplier_node = builder.node("Supplier", supplier_key, supplier_name)
                for agency_identity in agency_info:
                    matching_key = next(
                        (
                            key
                            for key in supplier_counts_by_agency[agency_identity]
                            if str(key[0]) == supplier_key
                        ),
                        None,
                    )
                    if matching_key is None:
                        continue
                    for bid_node in sorted(
                        supplier_bid_nodes[(agency_identity, matching_key)]
                    ):
                        common_bid_node_ids.add(bid_node)
                        builder.edge(bid_node, supplier_node, "AWARDED_TO")

            # 복수 기관 공통업체 질문의 그래프에는 공통업체가 수주한 사업만 남긴다.
            # 교집합이 없으면 기관 노드만 남아 기관별 업체가 대체 결과처럼 보이지 않는다.
            builder.edges = {
                edge_key: edge
                for edge_key, edge in builder.edges.items()
                if edge.get("source") in common_bid_node_ids
                or edge.get("target") in common_bid_node_ids
            }
            connected_node_ids = {
                str(edge.get(endpoint))
                for edge in builder.edges.values()
                for endpoint in ("source", "target")
                if edge.get(endpoint)
            }
            builder.nodes = {
                node_id: node
                for node_id, node in builder.nodes.items()
                if node.get("label") == "Agency" or node_id in connected_node_ids
            }
        else:
            for agency_identity in agency_info:
                supplier_counts = supplier_counts_by_agency[agency_identity]
                agency_result = next(
                    (
                        item
                        for item in agency_results
                        if str(item.get("agency_key") or item.get("agency_name"))
                        == agency_identity
                    ),
                    None,
                )
                agency_rankings = (agency_result or {}).get("rankings") or []
                flattened_rankings.extend(agency_rankings)
                ranked_supplier_keys.extend(
                    str(item["key"]) for item in agency_rankings if item.get("key")
                )
                graph_supplier_keys = sorted(
                    supplier_counts,
                    key=lambda item: (-supplier_counts[item], item[1], item[0]),
                )
                if graph_top_k is not None:
                    graph_supplier_keys = graph_supplier_keys[:graph_top_k]
                for key in graph_supplier_keys:
                    supplier_node = builder.node("Supplier", key[0], key[1])
                    for bid_node in sorted(supplier_bid_nodes[(agency_identity, key)]):
                        builder.edge(bid_node, supplier_node, "AWARDED_TO")
        builder.rankings = flattened_rankings
        builder.metrics.update(
            {
                "agency_key": agency_keys[0] if len(agency_keys) == 1 else None,
                "agency_keys": agency_keys,
                "agency_name": " · ".join(matched_agency_names) if matched_agency_names else " · ".join(agency_names),
                "bid_count": sum(item["bid_count"] for item in agency_results) or analyzed_bid_count,
                "contract_count": sum(item["contract_count"] for item in agency_results),
                "participant_supplier_count": sum(
                    item["participant_supplier_count"] for item in agency_results
                ),
                "top_categories": [
                    {"name": name, "count": count}
                    for name, count in category_counts.most_common(request.top_k)
                ],
                "top_it_categories": [
                    {"name": name, "count": count}
                    for name, count in it_category_counts.most_common(request.top_k)
                ],
                "repeat_award_suppliers": sum(
                    item["repeat_award_suppliers"] for item in agency_results
                ),
                "agency_results": agency_results,
                "common_supplier_count": common_supplier_count,
                "target_agency_ranking_mode": ranking_mode,
                "target_agency_ranking_scope": (
                    "모든 대상 기관에서 수주한 공통 업체의 기관별 수주 건수 합계"
                    if len(agency_info) > 1 and common_only
                    else "각 대상 기관별 기간 내 반복 수주 건수"
                    if len(agency_info) > 1
                    else "해당 기관의 기간 내 반복 수주 건수"
                ),
            }
        )
        if ranked_supplier_keys and requests_other_agency_scope(request.question):
            other_rows = self.graph.run(
                """
                UNWIND $supplier_keys AS supplier_key
                MATCH (contract:Contract)-[:AWARDED_TO]->(supplier:Supplier {supplier_key: supplier_key})
                MATCH (other:Agency)-[:DEMANDED_CONTRACT]->(contract)
                WHERE other.agency_code <> $agency_key
                  AND NOT (
                      coalesce(other.agency_code, '') IN $agency_keys
                      OR other.name IN $matched_agency_names
                  )
                  AND (
                      contract.business_type IN $business_types
                      OR EXISTS {
                          MATCH (related_bid:BidNotice)-[:RESULTED_IN]->(contract)
                          WHERE related_bid.business_type IN $business_types
                      }
                  )
                  AND (
                      NOT $it_only
                      OR coalesce(contract.is_it, false)
                      OR EXISTS {
                          MATCH (related_bid:BidNotice)-[:RESULTED_IN]->(contract)
                          WHERE coalesce(related_bid.is_it, false)
                      }
                  )
                  AND (
                      size($it_categories) = 0
                      OR any(it IN coalesce(contract.it_categories, []) WHERE it IN $it_categories)
                      OR EXISTS {
                          MATCH (related_bid:BidNotice)-[:RESULTED_IN]->(contract)
                          WHERE any(it IN coalesce(related_bid.it_categories, []) WHERE it IN $it_categories)
                      }
                  )
                  AND contract.contract_date IS NOT NULL
                  AND left(toString(contract.contract_date), 10) >= $start_date
                  AND left(toString(contract.contract_date), 10) <= $end_date
                WITH supplier.supplier_key AS supplier_key,
                     supplier.name AS supplier_name,
                     other.agency_code AS agency_key,
                     other.name AS agency_name,
                     count(DISTINCT contract) AS contract_count,
                     collect(DISTINCT contract.title)[0..5] AS contract_titles,
                     collect(DISTINCT {
                         key: contract.contract_key,
                         title: contract.title,
                         contract_date: toString(contract.contract_date),
                         business_type: contract.business_type,
                         is_it: coalesce(contract.is_it, false),
                         it_categories: coalesce(contract.it_categories, [])
                     })[0..8] AS contracts
                RETURN supplier_key, supplier_name, agency_key, agency_name,
                       '수요기관' AS institution_role,
                       contract_count, contract_titles, contracts
                ORDER BY contract_count DESC
                LIMIT 30
                """,
                {
                    **self._base_params(request),
                    "supplier_keys": ranked_supplier_keys,
                    "agency_key": agency_keys[0] if agency_keys else "",
                    "agency_keys": agency_keys,
                    "matched_agency_names": matched_agency_names,
                },
            )
            builder.metrics["other_agency_business"] = other_rows
            for row in other_rows:
                agency_key = row.get("agency_key") or row.get("agency_name")
                agency_node = builder.node(
                    "Agency",
                    agency_key,
                    row.get("agency_name"),
                    institution_role=row.get("institution_role"),
                    visual_column=4,
                    visual_column_name="다른 수요기관",
                )
                supplier_key = row.get("supplier_key")
                supplier_node = _node_id("Supplier", supplier_key) if supplier_key else None
                if supplier_node not in builder.nodes:
                    supplier_node = builder.node(
                        "Supplier",
                        supplier_key,
                        row.get("supplier_name"),
                    )
                for contract in row.get("contracts") or []:
                    if not contract or not contract.get("title"):
                        continue
                    contract_key = contract.get("key") or "|".join(
                        (
                            str(supplier_key or ""),
                            str(agency_key or ""),
                            str(contract.get("title") or ""),
                            str(contract.get("contract_date") or "")[:10],
                        )
                    )
                    contract_node = builder.node(
                        "Contract",
                        contract_key,
                        contract.get("title"),
                        contract_date=contract.get("contract_date"),
                        business_type=contract.get("business_type"),
                        is_it=bool(contract.get("is_it")),
                        it_categories=contract.get("it_categories") or [],
                        visual_column=3,
                        visual_column_name="외부 수주사업",
                    )
                    builder.edge(agency_node, contract_node, "SIGNED_OR_DEMANDED")
                    builder.edge(contract_node, supplier_node, "AWARDED_TO")

    def _supplier_expansion(
        self,
        builder: ResultBuilder,
        request: ProcurementAnalysisRequest,
        supplier_name: str,
        *,
        agency_names: list[str] | None = None,
    ) -> None:
        agency_names = agency_names or []
        rows = self.graph.run(
            """
            MATCH (supplier:Supplier)
            WHERE toLower(supplier.name) CONTAINS toLower($supplier_name)
               OR toLower(coalesce(supplier.normalized_name, '')) CONTAINS toLower($supplier_name)
               OR supplier.business_no = replace($supplier_name, '-', '')
            WITH supplier ORDER BY CASE WHEN supplier.name = $supplier_name THEN 0 ELSE 1 END LIMIT 1
            MATCH (contract:Contract)-[:AWARDED_TO]->(supplier)
            WHERE contract.business_type IN $business_types
              AND (NOT $it_only OR coalesce(contract.is_it, false))
              AND (size($it_categories) = 0 OR any(it IN coalesce(contract.it_categories, []) WHERE it IN $it_categories))
              AND contract.contract_date IS NOT NULL
              AND left(toString(contract.contract_date), 10) >= $start_date
              AND left(toString(contract.contract_date), 10) <= $end_date
              AND (
                  size($agency_names) = 0
                  OR EXISTS {
                      MATCH (scoped_agency:Agency)-[:SIGNED|DEMANDED_CONTRACT]->(contract)
                      WHERE scoped_agency.name IN $agency_names
                  }
              )
            OPTIONAL MATCH (agency:Agency)-[:SIGNED|DEMANDED_CONTRACT]->(contract)
            WHERE size($agency_names) = 0 OR agency.name IN $agency_names
            OPTIONAL MATCH (contract)-[:IN_CATEGORY]->(category:Category)
            OPTIONAL MATCH (contract)-[:USES_TECH]->(technology:Technology)
            RETURN supplier.supplier_key AS supplier_key, supplier.name AS supplier_name,
                   contract.contract_key AS contract_key, contract.title AS contract_title,
                   contract.unified_contract_no AS unified_contract_no,
                   contract.decision_contract_no AS decision_contract_no,
                   toString(contract.contract_date) AS contract_date,
                   contract.amount AS amount, contract.business_type AS business_type,
                   coalesce(contract.is_it, false) AS is_it,
                   coalesce(contract.it_categories, []) AS it_categories,
                   collect(DISTINCT {key: agency.agency_code, name: agency.name}) AS agencies,
                   collect(DISTINCT category.name) AS categories,
                   collect(DISTINCT technology.name) AS technologies
            ORDER BY contract_date
            LIMIT $row_limit
            """,
            {
                **self._base_params(request),
                "supplier_name": supplier_name,
                "agency_names": agency_names,
            },
        )
        # One procurement contract can be connected to multiple IT domains or
        # can arrive through multiple contract API views. Count the business
        # once, while preserving the union of its classifications and agencies.
        #
        # API views do not always agree on amount/agency, so those fields must
        # not be part of the fallback identity. The same supplier/title/date is
        # the stable business fact used by the evidence table as well.
        unique_rows: list[dict[str, Any]] = []
        identity_to_row: dict[str, dict[str, Any]] = {}
        for row in rows:
            official_key = str(
                row.get("unified_contract_no")
                or row.get("decision_contract_no")
                or row.get("contract_key")
                or ""
            )
            title_key = normalized_name(row.get("contract_title"))
            date_key = str(row.get("contract_date") or "")[:10]
            business_fingerprint = (
                "|".join((title_key, date_key, str(row.get("business_type") or "")))
                if title_key and date_key
                else ""
            )
            existing = identity_to_row.get(official_key) or identity_to_row.get(business_fingerprint)
            if existing is None:
                existing = dict(row)
                existing["agencies"] = list(row.get("agencies") or [])
                existing["categories"] = list(dict.fromkeys(row.get("categories") or []))
                existing["technologies"] = list(dict.fromkeys(row.get("technologies") or []))
                existing["it_categories"] = list(dict.fromkeys(row.get("it_categories") or []))
                existing["analysis_contract_id"] = official_key or business_fingerprint
                unique_rows.append(existing)
            else:
                agency_by_key = {
                    str(item.get("key")): item
                    for item in (existing.get("agencies") or []) + (row.get("agencies") or [])
                    if item and item.get("key")
                }
                existing["agencies"] = list(agency_by_key.values())
                for field in ("categories", "technologies", "it_categories"):
                    existing[field] = list(
                        dict.fromkeys((existing.get(field) or []) + (row.get(field) or []))
                    )
            if official_key:
                identity_to_row[official_key] = existing
            if business_fingerprint:
                identity_to_row[business_fingerprint] = existing
        rows = unique_rows
        agency_years: dict[str, set[int]] = defaultdict(set)
        agency_contracts: dict[str, set[str]] = defaultdict(set)
        agency_projects: dict[str, set[str]] = defaultdict(set)
        category_years: dict[str, set[int]] = defaultdict(set)
        technology_years: dict[str, set[int]] = defaultdict(set)
        supplier_key = None
        supplier_display_name = supplier_name
        for row in rows:
            supplier_key = row.get("supplier_key")
            supplier_display_name = row.get("supplier_name") or supplier_display_name
            year = int(str(row.get("contract_date") or "0000")[:4] or 0)
            analysis_contract_id = str(
                row.get("analysis_contract_id") or row.get("contract_key") or ""
            )
            supplier_node = builder.node("Supplier", supplier_key, row.get("supplier_name"))
            contract_node = builder.node(
                "Contract",
                analysis_contract_id,
                row.get("contract_title"),
                contract_date=row.get("contract_date"),
                amount=row.get("amount"),
                business_type=row.get("business_type"),
                is_it=bool(row.get("is_it")),
                it_categories=row.get("it_categories") or [],
            )
            builder.edge(contract_node, supplier_node, "AWARDED_TO")
            business_type = row.get("business_type")
            if business_type:
                type_node = builder.node("BusinessType", business_type, business_type)
                builder.edge(contract_node, type_node, "IN_BUSINESS_TYPE")
            for it_category in row.get("it_categories") or []:
                domain_node = builder.node("ITDomain", it_category, it_category)
                builder.edge(contract_node, domain_node, "IN_IT_DOMAIN")
            agencies = [item for item in (row.get("agencies") or []) if item and item.get("key")]
            for agency in agencies:
                agency_name = agency.get("name") or agency["key"]
                agency_years[agency_name].add(year)
                agency_contracts[agency_name].add(analysis_contract_id)
                if row.get("contract_title"):
                    agency_projects[agency_name].add(str(row["contract_title"]))
                agency_node = builder.node("Agency", agency["key"], agency.get("name"))
                builder.edge(agency_node, contract_node, "SIGNED_OR_DEMANDED")
            for category in filter(None, row.get("categories") or []):
                category_years[category].add(year)
                category_node = builder.node("Category", category, category)
                builder.edge(contract_node, category_node, "IN_CATEGORY")
            for technology in filter(None, row.get("technologies") or []):
                technology_years[technology].add(year)
                technology_node = builder.node("Technology", technology, technology)
                builder.edge(contract_node, technology_node, "USES_TECH")
            builder.evidence_item(
                "Contract",
                analysis_contract_id,
                row.get("contract_title"),
                f"{row.get('contract_date') or '-'} · {', '.join(a.get('name') or '' for a in agencies)}",
                amount=row.get("amount"),
                categories=row.get("categories") or [],
                technologies=row.get("technologies") or [],
            )
        recent_cutoff = max(request.start_year, request.end_year - 1)
        new_agencies = sorted(name for name, years in agency_years.items() if min(years) >= recent_cutoff)
        new_categories = sorted(name for name, years in category_years.items() if min(years) >= recent_cutoff)
        new_technologies = sorted(name for name, years in technology_years.items() if min(years) >= recent_cutoff)
        ranking_rows = sorted(
            (
                (
                    name,
                    name,
                    len(agency_contracts[name]),
                    {
                        "contract_count": len(agency_contracts[name]),
                        "project_titles": sorted(agency_projects[name]),
                    },
                )
                for name, years in agency_years.items()
            ),
            key=lambda item: (item[2], item[1]),
            reverse=True,
        )[: request.top_k]
        builder.ranking(ranking_rows)
        builder.metrics.update(
            {
                "supplier_name": supplier_display_name,
                "contract_count": len(rows),
                "new_agencies": new_agencies,
                "new_categories": new_categories,
                "new_technologies": new_technologies,
                "category_timeline": {name: sorted(years) for name, years in category_years.items()},
                "technology_timeline": {name: sorted(years) for name, years in technology_years.items()},
            }
        )

    def _exact_bid_award_network(
        self,
        builder: ResultBuilder,
        request: ProcurementAnalysisRequest,
        bid_notice_no: str,
    ) -> None:
        rows = self.graph.run(
            """
            MATCH (candidate:BidNotice)
            WHERE candidate.bid_notice_no = $bid_notice_no
               OR candidate.bid_notice_no + coalesce(candidate.bid_notice_ord, '') = $bid_notice_no
            WITH candidate
            ORDER BY CASE
                         WHEN candidate.bid_notice_no + coalesce(candidate.bid_notice_ord, '') = $bid_notice_no
                             THEN 0
                         ELSE 1
                     END,
                     toString(candidate.notice_date) DESC,
                     coalesce(candidate.bid_notice_ord, '') DESC
            LIMIT 1
            WITH candidate AS bid
            WHERE bid.business_type IN $business_types
              AND (NOT $it_only OR coalesce(bid.is_it, false))
              AND (
                  size($it_categories) = 0
                  OR any(it IN coalesce(bid.it_categories, []) WHERE it IN $it_categories)
              )
            OPTIONAL MATCH (agency:Agency)-[:ISSUED|DEMANDED]->(bid)
            WITH bid, collect(DISTINCT {key: agency.agency_code, name: agency.name}) AS agencies
            OPTIONAL MATCH (bid)-[:RESULTED_IN]->(contract:Contract)
            OPTIONAL MATCH (contract)-[:AWARDED_TO]->(contract_winner:Supplier)
            OPTIONAL MATCH (direct_winner:Supplier)-[winner_participation:PARTICIPATED_IN]->(bid)
            WHERE coalesce(winner_participation.is_winner, false)
            RETURN bid.bid_key AS bid_key,
                   bid.bid_notice_no AS bid_notice_no,
                   bid.bid_notice_ord AS bid_notice_ord,
                   bid.title AS bid_title,
                   bid.business_type AS business_type,
                   coalesce(bid.is_it, false) AS is_it,
                   coalesce(bid.it_categories, []) AS it_categories,
                   toString(bid.notice_date) AS notice_date,
                   agencies,
                   contract.contract_key AS contract_key,
                   contract.title AS contract_title,
                   toString(contract.contract_date) AS contract_date,
                   contract.amount AS contract_amount,
                   collect(DISTINCT {
                       key: contract_winner.supplier_key,
                       name: contract_winner.name
                   }) AS contract_winners,
                   collect(DISTINCT {
                       key: direct_winner.supplier_key,
                       name: direct_winner.name
                   }) AS direct_winners
            ORDER BY contract_date DESC
            """,
            {
                **self._base_params(request),
                "bid_notice_no": bid_notice_no,
            },
        )
        if not rows:
            raise ProcurementAnalysisError(
                f"공고번호 {bid_notice_no}의 IT 공고를 현재 Neo4j 분석 범위에서 찾지 못했습니다."
            )

        winner_counts: Counter[tuple[str, str]] = Counter()
        winner_projects: dict[tuple[str, str], set[str]] = defaultdict(set)
        seen_winner_awards: set[tuple[str, str]] = set()
        seen_contracts: set[str] = set()
        bid_node: str | None = None
        for row in rows:
            bid_node = builder.node(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                bid_notice_no=row.get("bid_notice_no"),
                bid_notice_ord=row.get("bid_notice_ord"),
                notice_date=row.get("notice_date"),
                business_type=row.get("business_type"),
                is_it=bool(row.get("is_it")),
                it_categories=row.get("it_categories") or [],
            )
            for agency in row.get("agencies") or []:
                if not agency or not agency.get("key"):
                    continue
                agency_node = builder.node("Agency", agency["key"], agency.get("name"))
                builder.edge(agency_node, bid_node, "ISSUED_OR_DEMANDED")

            business_type = row.get("business_type")
            if business_type:
                type_node = builder.node("BusinessType", business_type, business_type)
                builder.edge(bid_node, type_node, "IN_BUSINESS_TYPE")
            for it_category in row.get("it_categories") or []:
                domain_node = builder.node("ITDomain", it_category, it_category)
                builder.edge(bid_node, domain_node, "IN_IT_DOMAIN")

            contract_key = row.get("contract_key")
            contract_node = builder.node(
                "Contract",
                contract_key,
                row.get("contract_title") or row.get("bid_title"),
                contract_date=row.get("contract_date"),
                contract_amount=row.get("contract_amount"),
                business_type=row.get("business_type"),
            )
            if contract_node:
                builder.edge(bid_node, contract_node, "RESULTED_IN")
                seen_contracts.add(str(contract_key))

            contract_winners = [
                item
                for item in (row.get("contract_winners") or [])
                if item and item.get("key")
            ]
            direct_winners = [
                item
                for item in (row.get("direct_winners") or [])
                if item and item.get("key")
            ]
            winners = direct_winners or contract_winners
            for winner in winners:
                key = (str(winner["key"]), str(winner.get("name") or winner["key"]))
                award_identity = (str(contract_key or row.get("bid_key")), key[0])
                if award_identity not in seen_winner_awards:
                    seen_winner_awards.add(award_identity)
                    winner_counts[key] += 1
                    if row.get("bid_title"):
                        winner_projects[key].add(str(row["bid_title"]))
                supplier_node = builder.node("Supplier", key[0], key[1])
                builder.edge(contract_node or bid_node, supplier_node, "AWARDED_TO")

        first = rows[0]
        builder.evidence_item(
            "BidNotice",
            first.get("bid_key"),
            first.get("bid_title"),
            f"공고번호 {first.get('bid_notice_no') or bid_notice_no} 직접 조회",
            bid_notice_no=first.get("bid_notice_no") or bid_notice_no,
            bid_notice_ord=first.get("bid_notice_ord"),
        )
        ranked = [
            (
                key,
                name,
                count,
                {
                    "win_count": count,
                    "award_count": count,
                    "participation_count": 0,
                    "project_titles": sorted(winner_projects[(key, name)]),
                },
            )
            for (key, name), count in winner_counts.most_common()
        ]
        builder.ranking(ranked)
        builder.metrics.update(
            {
                "bid_notice_no": first.get("bid_notice_no") or bid_notice_no,
                "bid_count": 1,
                "contract_count": len(seen_contracts),
                "winner_count": len(winner_counts),
                "supplier_count": len(winner_counts),
                "exact_bid_lookup": True,
            }
        )

    def _similar_business_network(
        self,
        builder: ResultBuilder,
        request: ProcurementAnalysisRequest,
        similar_bids: list[dict[str, Any]],
    ) -> None:
        bid_keys = [item["bid_key"] for item in similar_bids]
        if not bid_keys:
            builder.metrics.update(
                {
                    "similar_bid_count": 0,
                    "supplier_count": 0,
                    "winner_count": 0,
                    "bidder_only_supplier_count": 0,
                    "bidder_only_rankings": [],
                }
            )
            return
        rows = self.graph.run(
            """
            UNWIND $bid_keys AS bid_key
            MATCH (bid:BidNotice {bid_key: bid_key})
            OPTIONAL MATCH (agency:Agency)-[:ISSUED|DEMANDED]->(bid)
            OPTIONAL MATCH (supplier:Supplier)-[participation:PARTICIPATED_IN]->(bid)
            OPTIONAL MATCH (bid)-[:RESULTED_IN]->(:Contract)-[:AWARDED_TO]->(winner:Supplier)
            OPTIONAL MATCH (bid)-[:IN_CATEGORY]->(category:Category)
            OPTIONAL MATCH (bid)-[:REQUIRES_TECH]->(technology:Technology)
            RETURN bid.bid_key AS bid_key, bid.title AS bid_title,
                   bid.business_type AS business_type,
                   coalesce(bid.is_it, false) AS is_it,
                   coalesce(bid.it_categories, []) AS it_categories,
                   collect(DISTINCT {key: agency.agency_code, name: agency.name}) AS agencies,
                   collect(DISTINCT {
                       key: supplier.supplier_key, name: supplier.name,
                       winner: coalesce(participation.is_winner, false)
                   }) AS suppliers,
                   collect(DISTINCT {
                       key: winner.supplier_key, name: winner.name
                   }) AS winners,
                   collect(DISTINCT category.name) AS categories,
                   collect(DISTINCT technology.name) AS technologies
            """,
            {"bid_keys": bid_keys},
        )
        participation_counts: Counter[tuple[str, str]] = Counter()
        win_counts: Counter[tuple[str, str]] = Counter()
        supplier_projects: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        winner_bid_nodes: dict[tuple[str, str], set[str]] = defaultdict(set)
        hit_by_key = {str(item.get("bid_key")): item for item in similar_bids}
        for row in rows:
            bid_node = builder.node(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                business_type=row.get("business_type"),
                is_it=bool(row.get("is_it")),
                it_categories=row.get("it_categories") or [],
            )
            business_type = row.get("business_type")
            if business_type:
                type_node = builder.node("BusinessType", business_type, business_type)
                builder.edge(bid_node, type_node, "IN_BUSINESS_TYPE")
            for it_category in row.get("it_categories") or []:
                domain_node = builder.node("ITDomain", it_category, it_category)
                builder.edge(bid_node, domain_node, "IN_IT_DOMAIN")
            for agency in row.get("agencies") or []:
                if not agency or not agency.get("key"):
                    continue
                agency_node = builder.node("Agency", agency["key"], agency.get("name"))
                builder.edge(agency_node, bid_node, "ISSUED_OR_DEMANDED")
            row_winners: dict[str, tuple[str, str]] = {}
            for supplier in row.get("suppliers") or []:
                if not supplier or not supplier.get("key"):
                    continue
                key = (supplier["key"], supplier.get("name") or supplier["key"])
                participation_counts[key] += 1
                if row.get("bid_title"):
                    supplier_projects[key][str(row["bid_title"])] = str(
                        (hit_by_key.get(str(row.get("bid_key"))) or {}).get("business_type") or "미분류"
                    )
                if supplier.get("winner"):
                    row_winners[key[0]] = key
            for winner in row.get("winners") or []:
                if not winner or not winner.get("key"):
                    continue
                key = (winner["key"], winner.get("name") or winner["key"])
                row_winners[key[0]] = key
            for key in row_winners.values():
                win_counts[key] += 1
                if row.get("bid_title"):
                    supplier_projects[key][str(row["bid_title"])] = str(
                        (hit_by_key.get(str(row.get("bid_key"))) or {}).get(
                            "business_type"
                        )
                        or "미분류"
                    )
                if bid_node:
                    winner_bid_nodes[key].add(bid_node)
            for category in filter(None, row.get("categories") or []):
                category_node = builder.node("Category", category, category)
                builder.edge(bid_node, category_node, "IN_CATEGORY")
            for technology in filter(None, row.get("technologies") or []):
                technology_node = builder.node("Technology", technology, technology)
                builder.edge(bid_node, technology_node, "REQUIRES_TECH")
            hit = next((item for item in similar_bids if item["bid_key"] == row.get("bid_key")), None)
            builder.evidence_item(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                "유사사업 검색 및 경쟁·수주 관계 근거",
                score=(hit or {}).get("final_score"),
                categories=row.get("categories") or [],
                technologies=row.get("technologies") or [],
            )
        graph_winner_keys = sorted(
            win_counts,
            key=lambda item: (
                -win_counts[item],
                -participation_counts[item],
                item[1],
                item[0],
            ),
        )
        graph_top_k = explicit_top_k(request.question)
        if graph_top_k is not None:
            graph_winner_keys = graph_winner_keys[:graph_top_k]
        for key in graph_winner_keys:
            supplier_node = builder.node("Supplier", key[0], key[1])
            for bid_node in sorted(winner_bid_nodes[key]):
                builder.edge(bid_node, supplier_node, "AWARDED_TO")

        ranking_rows = []
        bidder_only_rows = []
        ranking_supplier_keys = set(participation_counts) | set(win_counts)
        for key, name in sorted(ranking_supplier_keys, key=lambda item: (item[1], item[0])):
            count = participation_counts[(key, name)]
            wins = win_counts[(key, name)]
            metrics = {
                "participation_count": count,
                "win_count": wins,
                "project_titles": sorted(supplier_projects[(key, name)]),
                "projects": [
                    {"title": title, "business_type": business_type}
                    for title, business_type in sorted(
                        supplier_projects[(key, name)].items()
                    )
                ],
            }
            target_rows = ranking_rows if wins > 0 else bidder_only_rows
            target_rows.append(
                (key, name, wins if wins > 0 else count, metrics)
            )
        ranking_rows.sort(
            key=lambda item: (
                -item[3]["win_count"],
                -item[3]["participation_count"],
                item[1],
                item[0],
            )
        )
        bidder_only_rows.sort(
            key=lambda item: (-item[3]["participation_count"], item[1], item[0])
        )
        builder.ranking(ranking_rows[: request.top_k])
        builder.metrics["bidder_only_rankings"] = [
            {
                "rank": rank,
                "key": key,
                "name": name,
                "score": round(float(score), 6),
                "metrics": metrics,
            }
            for rank, (key, name, score, metrics) in enumerate(
                bidder_only_rows[: request.top_k], start=1
            )
        ]
        builder.metrics.update(
            {
                "similar_bid_count": len(rows),
                "supplier_count": len(participation_counts),
                "winner_count": len(win_counts),
                "bidder_only_supplier_count": len(bidder_only_rows),
            }
        )

    def _maintenance_relationship(
        self,
        builder: ResultBuilder,
        request: ProcurementAnalysisRequest,
        agency_name: str,
    ) -> None:
        rows = self.graph.run(
            """
            MATCH (agency:Agency)
            WHERE toLower(agency.name) CONTAINS toLower($agency_name)
               OR agency.source_code = $agency_name
            WITH agency ORDER BY CASE WHEN agency.name = $agency_name THEN 0 ELSE 1 END LIMIT 1
            MATCH (agency)-[:ISSUED|DEMANDED]->(bid:BidNotice)
            WHERE bid.business_type IN $business_types
              AND (NOT $it_only OR coalesce(bid.is_it, false))
              AND (size($it_categories) = 0 OR any(it IN coalesce(bid.it_categories, []) WHERE it IN $it_categories))
              AND bid.notice_date IS NOT NULL
              AND left(toString(bid.notice_date), 10) >= $start_date
              AND left(toString(bid.notice_date), 10) <= $end_date
              AND (bid.title CONTAINS '유지보수' OR bid.title CONTAINS '통합유지'
                   OR bid.title CONTAINS '운영관리' OR bid.title CONTAINS '운영 및 유지')
            OPTIONAL MATCH (bid)-[:RESULTED_IN]->(contract:Contract)-[:AWARDED_TO]->(supplier:Supplier)
            OPTIONAL MATCH (participant:Supplier)-[participation:PARTICIPATED_IN]->(bid)
            RETURN agency.agency_code AS agency_key, agency.name AS agency_name,
                   bid.bid_key AS bid_key, bid.title AS bid_title,
                   toString(bid.notice_date) AS notice_date, bid.business_type AS business_type,
                   coalesce(bid.is_it, false) AS is_it,
                   coalesce(bid.it_categories, []) AS it_categories,
                   collect(DISTINCT {key: supplier.supplier_key, name: supplier.name}) AS winners,
                   collect(DISTINCT {key: participant.supplier_key, name: participant.name}) AS participants
            ORDER BY notice_date DESC
            LIMIT $row_limit
            """,
            {**self._base_params(request), "agency_name": agency_name},
        )
        wins: Counter[tuple[str, str]] = Counter()
        participations: Counter[tuple[str, str]] = Counter()
        supplier_projects: dict[tuple[str, str], set[str]] = defaultdict(set)
        winner_bid_nodes: dict[tuple[str, str], set[str]] = defaultdict(set)
        for row in rows:
            agency_node = builder.node("Agency", row.get("agency_key"), row.get("agency_name"))
            bid_node = builder.node(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                notice_date=row.get("notice_date"),
                business_type=row.get("business_type"),
                is_it=bool(row.get("is_it")),
                it_categories=row.get("it_categories") or [],
            )
            builder.edge(agency_node, bid_node, "MAINTENANCE_PROJECT")
            business_type = row.get("business_type")
            if business_type:
                type_node = builder.node("BusinessType", business_type, business_type)
                builder.edge(bid_node, type_node, "IN_BUSINESS_TYPE")
            for it_category in row.get("it_categories") or []:
                domain_node = builder.node("ITDomain", it_category, it_category)
                builder.edge(bid_node, domain_node, "IN_IT_DOMAIN")
            for winner in row.get("winners") or []:
                if winner and winner.get("key"):
                    key = (winner["key"], winner.get("name") or winner["key"])
                    wins[key] += 1
                    if row.get("bid_title"):
                        supplier_projects[key].add(str(row["bid_title"]))
                    if bid_node:
                        winner_bid_nodes[key].add(bid_node)
            for participant in row.get("participants") or []:
                if participant and participant.get("key"):
                    key = (participant["key"], participant.get("name") or participant["key"])
                    participations[key] += 1
                    if row.get("bid_title"):
                        supplier_projects[key].add(str(row["bid_title"]))
            builder.evidence_item(
                "BidNotice",
                row.get("bid_key"),
                row.get("bid_title"),
                f"{row.get('notice_date') or '-'} · 유지보수 관계 근거",
                winners=[item.get("name") for item in row.get("winners") or [] if item],
            )
        graph_winner_keys = sorted(
            wins,
            key=lambda item: (-wins[item], -participations[item], item[1], item[0]),
        )
        graph_top_k = explicit_top_k(request.question)
        if graph_top_k is not None:
            graph_winner_keys = graph_winner_keys[:graph_top_k]
        for key in graph_winner_keys:
            supplier_node = builder.node("Supplier", key[0], key[1])
            for bid_node in sorted(winner_bid_nodes[key]):
                builder.edge(bid_node, supplier_node, "AWARDED_TO")

        ranking_rows = [
            (
                key,
                name,
                count * 3 + participations[(key, name)],
                {
                    "win_count": count,
                    "participation_count": participations[(key, name)],
                    "project_titles": sorted(supplier_projects[(key, name)]),
                },
            )
            for (key, name), count in wins.items()
        ]
        ranking_rows.sort(key=lambda item: item[2], reverse=True)
        builder.ranking(ranking_rows[: request.top_k])
        incumbent_keys = [supplier[0] for supplier, _ in wins.most_common(request.top_k)]
        agency_key = rows[0].get("agency_key") if rows else None
        if incumbent_keys:
            new_build_rows = self.graph.run(
                """
                UNWIND $supplier_keys AS supplier_key
                MATCH (supplier:Supplier {supplier_key: supplier_key})
                MATCH (agency:Agency {agency_code: $agency_key})-[:ISSUED|DEMANDED]->(bid:BidNotice)
                WHERE bid.business_type IN $business_types
                  AND (NOT $it_only OR coalesce(bid.is_it, false))
                  AND (size($it_categories) = 0 OR any(it IN coalesce(bid.it_categories, []) WHERE it IN $it_categories))
                  AND bid.notice_date IS NOT NULL
                  AND left(toString(bid.notice_date), 10) >= $start_date
                  AND left(toString(bid.notice_date), 10) <= $end_date
                  AND NOT (bid.title CONTAINS '유지보수' OR bid.title CONTAINS '통합유지'
                           OR bid.title CONTAINS '운영관리' OR bid.title CONTAINS '운영 및 유지')
                OPTIONAL MATCH (supplier)-[participation:PARTICIPATED_IN]->(bid)
                OPTIONAL MATCH (bid)-[:RESULTED_IN]->(contract:Contract)-[:AWARDED_TO]->(supplier)
                WITH supplier, bid, participation, contract
                WHERE participation IS NOT NULL OR contract IS NOT NULL
                RETURN supplier.supplier_key AS supplier_key, supplier.name AS supplier_name,
                       count(DISTINCT bid) AS new_build_participation_count,
                       count(DISTINCT contract) AS new_build_win_count
                ORDER BY new_build_win_count DESC, new_build_participation_count DESC
                """,
                {
                    **self._base_params(request),
                    "supplier_keys": incumbent_keys,
                    "agency_key": agency_key,
                },
            )
            relations = self.graph.run(
                """
                MATCH (ours:Supplier)
                WHERE ours.business_no = $our_business_no
                   OR toLower(ours.name) CONTAINS toLower($our_company_name)
                UNWIND $supplier_keys AS supplier_key
                MATCH (other:Supplier {supplier_key: supplier_key})
                OPTIONAL MATCH (ours)-[competition:COMPETED_WITH]-(other)
                OPTIONAL MATCH (ours)-[cooperation:COOPERATED_WITH]-(other)
                RETURN other.supplier_key AS supplier_key, other.name AS supplier_name,
                       coalesce(competition.competition_count, 0) AS competition_count,
                       coalesce(cooperation.cooperation_count, 0) AS cooperation_count
                """,
                {
                    "our_business_no": settings.procurement_our_company_bizno,
                    "our_company_name": self._default_supplier_name(),
                    "supplier_keys": incumbent_keys,
                },
            )
            builder.metrics["incumbent_new_build_activity"] = new_build_rows
            builder.metrics["our_company_relationships"] = relations
            our_node = builder.node(
                "Supplier",
                settings.procurement_our_company_bizno,
                self._default_supplier_name(),
            )
            for relation in relations:
                supplier_node = builder.node(
                    "Supplier",
                    relation.get("supplier_key"),
                    relation.get("supplier_name"),
                )
                if relation.get("competition_count"):
                    builder.edge(
                        our_node,
                        supplier_node,
                        "COMPETED_WITH",
                        count=relation.get("competition_count"),
                    )
                if relation.get("cooperation_count"):
                    builder.edge(
                        our_node,
                        supplier_node,
                        "COOPERATED_WITH",
                        count=relation.get("cooperation_count"),
                    )
        builder.metrics.update(
            {
                "maintenance_bid_count": len(rows),
                "incumbent_supplier_count": len(wins),
            }
        )

    @staticmethod
    def _fallback_answer(
        question_type: ProcurementQuestionType,
        builder: ResultBuilder,
    ) -> str:
        label = next(
            (item["name"] for item in QUESTION_TYPE_INFO if item["code"] == question_type),
            "공공조달 관계분석",
        )
        if not builder.evidence:
            return f"{label} 조건에 해당하는 근거 데이터를 찾지 못했습니다. 질문의 기관·업체명과 현재 적재 범위를 확인하세요."
        if (
            question_type == ProcurementQuestionType.AGENCY_RELATIONSHIP
            and builder.metrics.get("target_agency_ranking_mode")
            == "common_suppliers_across_all_agencies"
        ):
            agency_results = builder.metrics.get("agency_results") or []
            agency_names = [
                str(item.get("agency_name"))
                for item in agency_results
                if item.get("agency_name")
            ]
            if not builder.rankings:
                return (
                    f"{'과 '.join(agency_names)} 모두에서 수주한 업체가 없습니다."
                    if agency_names
                    else "모든 질문 대상 기관에서 수주한 공통 업체가 없습니다."
                )
            top = builder.rankings[0]
            return (
                f"{len(agency_names)}개 대상 기관 모두에서 수주한 공통 업체 "
                f"{builder.metrics.get('common_supplier_count', 0)}개를 확인했습니다. "
                f"대상 기관 수주 건수 합계 1위는 {top['name']} "
                f"({(top.get('metrics') or {}).get('award_count', 0)}건)입니다."
            )
        if question_type in {
            ProcurementQuestionType.COMPETITION_LANDSCAPE,
            ProcurementQuestionType.MARKET_ECOSYSTEM,
        } and not builder.rankings:
            bidder_only_count = int(
                builder.metrics.get("bidder_only_supplier_count") or 0
            )
            if bidder_only_count:
                return (
                    "유사 사업에서 수주 실적이 확인된 경쟁업체는 없습니다. "
                    f"수주 없이 투찰만 한 업체는 {bidder_only_count}개입니다."
                )
        top = builder.rankings[0]["name"] if builder.rankings else "순위 산정 대상 없음"
        return (
            f"{label} 결과, 근거 {len(builder.evidence)}건과 관계 노드 "
            f"{len(builder.nodes)}개를 확인했습니다. 상위 분석 대상은 {top}입니다."
        )

    @staticmethod
    def _generate_answer(
        question: str,
        question_type: ProcurementQuestionType,
        filters: dict[str, Any],
        builder: ResultBuilder,
    ) -> str:
        from app.services.ollama_service import generate_with_ollama

        primary_metrics = dict(builder.metrics)
        other_agency_business = primary_metrics.pop("other_agency_business", [])
        agency_results = primary_metrics.get("agency_results") or []
        if len(agency_results) > 1:
            for combined_metric in (
                "bid_count",
                "contract_count",
                "participant_supplier_count",
                "repeat_award_suppliers",
            ):
                primary_metrics.pop(combined_metric, None)
        context = {
            "question_type": question_type.value,
            "filters": filters,
            "primary_scope": {
                "description": "질문 대상 기관·업체와 선택 기간의 직접 분석 결과",
                "metrics": primary_metrics,
                "rankings": builder.rankings[:10],
                "evidence": builder.evidence[:20],
            },
            "other_agency_scope": {
                "description": "위 순위 업체가 질문 대상이 아닌 다른 기관에서 수행한 계약. contract_count는 다른 기관 계약 건수이며 질문 대상 기관 수주 건수가 아님",
                "rows": other_agency_business,
            },
        }
        prompt = (
            "다음 공공조달 관계분석 근거만 사용하여 질문에 답하세요. "
            "확인되지 않은 사실은 추정하지 말고, 수치·업체·기관·기간과 판단 이유를 명시하세요. "
            "primary_scope의 rankings만 질문 대상 기관의 수주 순위로 사용하세요. "
            "복수 기관의 target_agency_ranking_mode가 common_suppliers_across_all_agencies이면 "
            "rankings는 모든 대상 기관에서 실제 수주한 공통 업체만의 순위입니다. "
            "공통 업체가 0개이면 기관별 업체 순위를 대신 제시하지 말고 공통 수주업체가 없다고만 답하세요. "
            "공통 업체 순위의 award_count는 agency_awards에 있는 기관별 수주 건수의 합계이며, 기관별 값도 함께 설명하세요. "
            "경쟁구도 분석의 rankings에는 수주 실적이 있는 업체만 있습니다. "
            "bidder_only_rankings는 실제 투찰했지만 수주 건수가 0인 업체이므로 수주업체나 주요 경쟁업체라고 표현하지 말고 투찰 경쟁업체로 분리하세요. "
            "질문 대상 기관은 filters의 agency_name에 적힌 기관으로만 한정하세요. "
            "other_agency_scope의 contract_count를 질문 대상 기관의 수주 건수로 절대 표현하지 마세요. "
            "다른 기관은 other_agency_scope의 실제 계약 행에 존재할 때만 거래기관으로 설명하세요. "
            "유사사업 검색 결과는 이 분석 데이터에 포함되지 않으며 분석 근거로 사용해서는 안 됩니다. "
            "두 범위의 건수를 합치거나 서로 바꾸어 설명하지 마세요. "
            "final_score 같은 내부 영문 필드명은 답변에 표시하지 말고 점수 값만 표시하세요. "
            "question_type, primary_scope, other_agency_scope, rankings, evidence, "
            "metrics, rows 같은 JSON 내부 키를 괄호나 영문으로 노출하지 말고 자연스러운 한국어로만 설명하세요. "
            "결론, 핵심 근거, 주의사항 순서의 간결한 한국어 보고서로 작성하세요.\n\n"
            f"질문: {question}\n분석 데이터: {json.dumps(context, ensure_ascii=False, default=str)[:24000]}"
        )
        answer = generate_with_ollama(
            prompt,
            system="당신은 공공조달 데이터 분석가입니다. 제공된 근거 밖의 내용을 만들지 않습니다.",
        )
        answer = re.sub(
            r"\s*\(\s*`?\s*(?:question_type|primary_scope|other_agency_scope|rankings|evidence|similar_bids|metrics|rows)\s*`?\s*\)",
            "",
            answer,
            flags=re.IGNORECASE,
        )
        answer = re.sub(
            r"`\s*final_score\s*[:=]\s*([^`]+)`",
            r"\1",
            answer,
            flags=re.IGNORECASE,
        )
        return re.sub(
            r"`?\bfinal_score\b`?\s*[:=]\s*",
            "",
            answer,
            flags=re.IGNORECASE,
        )
