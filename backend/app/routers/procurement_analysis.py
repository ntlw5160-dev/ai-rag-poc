from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.auth import CurrentUser
from app.config import settings
from app.procurement_analysis_schemas import (
    ProcurementAnalysisHealth,
    ProcurementAnalysisRequest,
    ProcurementAnalysisResponse,
    ProcurementQuestionTypeInfo,
    ProcurementSearchRequest,
    ProcurementSearchResponse,
)
from app.services.procurement_gds_service import ProcurementGdsError, ProcurementGdsService
from app.services.procurement_graph_client import ProcurementGraphClient, ProcurementGraphError
from app.services.procurement_hybrid_search_service import ProcurementHybridSearchService
from app.services.procurement_question_analysis_service import (
    ProcurementAnalysisError,
    ProcurementQuestionAnalysisService,
    QUESTION_TYPE_INFO,
)


router = APIRouter(prefix="/procurement-analysis", tags=["procurement-analysis"])


@router.get("/question-types", response_model=list[ProcurementQuestionTypeInfo])
def question_types(_: CurrentUser):
    return QUESTION_TYPE_INFO


@router.post("/search", response_model=ProcurementSearchResponse)
def hybrid_search(payload: ProcurementSearchRequest, _: CurrentUser):
    try:
        with ProcurementGraphClient() as graph:
            hits, metadata = ProcurementHybridSearchService(graph).search(
                payload.query,
                start_year=payload.start_year,
                end_year=payload.end_year,
                business_types=payload.business_types,
                limit=payload.top_k,
                use_reranker=payload.use_reranker,
            )
        return {"hits": hits, "metadata": metadata}
    except ProcurementGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Neo4j 검색을 실행할 수 없습니다: {exc}",
        ) from exc


@router.post("/run", response_model=ProcurementAnalysisResponse)
def run_analysis(payload: ProcurementAnalysisRequest, _: CurrentUser):
    try:
        with ProcurementGraphClient() as graph:
            return ProcurementQuestionAnalysisService(graph).analyze(payload)
    except (ProcurementGraphError, ProcurementAnalysisError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get("/gds/suppliers")
def gds_supplier_ranking(
    _: CurrentUser,
    relationship: str = Query("competition", pattern="^(competition|cooperation)$"),
    supplier_name: str | None = Query(None, max_length=300),
    limit: int = Query(10, ge=1, le=50),
):
    relationship_type = (
        "COMPETED_WITH" if relationship == "competition" else "COOPERATED_WITH"
    )
    try:
        with ProcurementGraphClient() as graph:
            return ProcurementGdsService(graph).supplier_centrality(
                relationship_type=relationship_type,
                supplier_name=supplier_name,
                limit=limit,
            )
    except (ProcurementGraphError, ProcurementGdsError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"GDS 분석을 실행할 수 없습니다: {exc}",
        ) from exc


@router.get("/filters/{filter_type}")
def filter_values(
    filter_type: str,
    _: CurrentUser,
    keyword: str | None = Query(None, max_length=300),
    limit: int = Query(30, ge=1, le=100),
):
    if filter_type not in {"agencies", "suppliers"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="filter_type은 agencies 또는 suppliers여야 합니다.",
        )
    label = "Agency" if filter_type == "agencies" else "Supplier"
    key_property = "agency_code" if filter_type == "agencies" else "supplier_key"
    query = f"""
        MATCH (item:{label})
        WHERE $keyword = '' OR toLower(item.name) CONTAINS toLower($keyword)
        RETURN item.{key_property} AS key, item.name AS name
        ORDER BY item.name
        LIMIT $limit
    """
    try:
        with ProcurementGraphClient() as graph:
            return graph.run(query, {"keyword": keyword or "", "limit": limit})
    except ProcurementGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"필터 값을 조회할 수 없습니다: {exc}",
        ) from exc


@router.get("/health", response_model=ProcurementAnalysisHealth)
def analysis_health(_: CurrentUser):
    try:
        with ProcurementGraphClient() as graph:
            graph.verify_connectivity()
            indexes = graph.run(
                """
                SHOW INDEXES YIELD name, state
                WHERE name IN $names
                RETURN name, state
                """,
                {
                    "names": [
                        settings.procurement_vector_index_name,
                        settings.procurement_fulltext_index_name,
                    ]
                },
            )
            states = {row["name"]: row["state"] for row in indexes}
            gds_version = ProcurementGdsService(graph).version()
        return {
            "neo4j": "ok",
            "gds": "ok" if gds_version else "unavailable",
            "gds_version": gds_version,
            "vector_index": states.get(settings.procurement_vector_index_name, "missing"),
            "fulltext_index": states.get(settings.procurement_fulltext_index_name, "missing"),
            "reranker_model": settings.procurement_reranker_model,
            "reranker_enabled": settings.procurement_reranker_enabled,
        }
    except ProcurementGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"나라장터 분석 환경 확인 실패: {exc}",
        ) from exc
