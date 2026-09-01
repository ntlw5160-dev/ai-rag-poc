from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.auth import AdminUser, CurrentUser
from app.config import settings
from app.database import get_db
from app.models import ProcurementAnalysisRun
from app.procurement_analysis_schemas import (
    ProcurementAnalysisBulkDeleteRequest,
    ProcurementAnalysisHistoryResponse,
    ProcurementAnalysisHealth,
    ProcurementAnalysisRequest,
    ProcurementAnalysisResponse,
    ProcurementQuestionTypeInfo,
    ProcurementSearchRequest,
    ProcurementSearchResponse,
)
from app.services.procurement_admin_status_service import build_admin_status
from app.services.procurement_analysis_store import ProcurementAnalysisStore, history_item, render_report_html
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
                it_only=payload.it_only,
                it_categories=payload.it_categories,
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
def run_analysis(
    payload: ProcurementAnalysisRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    try:
        with ProcurementGraphClient() as graph:
            result = ProcurementQuestionAnalysisService(graph).analyze(payload)
        row = ProcurementAnalysisStore(db).save(user.user_id, result)
        return result.model_copy(update={"analysis_run_id": row.analysis_run_id})
    except (ProcurementGraphError, ProcurementAnalysisError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get("/history", response_model=ProcurementAnalysisHistoryResponse)
def analysis_history(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    all_users: bool = Query(False),
):
    user_id = None if all_users and user.role == "ADMIN" else user.user_id
    rows, total = ProcurementAnalysisStore(db).list(user_id=user_id, limit=limit, offset=offset)
    return {"items": [history_item(row) for row in rows], "total": total}


@router.post("/history/bulk-delete")
def bulk_delete_analysis_history(
    payload: ProcurementAnalysisBulkDeleteRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    rows = []
    for analysis_run_id in payload.analysis_run_ids:
        row = db.get(ProcurementAnalysisRun, analysis_run_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"분석 결과 #{analysis_run_id}를 찾을 수 없습니다.",
            )
        if row.requested_by != user.user_id and user.role != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="선택한 분석 결과 중 삭제 권한이 없는 항목이 있습니다.",
            )
        rows.append(row)
    deleted_count = ProcurementAnalysisStore(db).delete_many(rows)
    return {"deleted_count": deleted_count}


def _owned_run(analysis_run_id: int, user: CurrentUser, db: Session):
    row = ProcurementAnalysisStore(db).get(analysis_run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 결과를 찾을 수 없습니다.")
    if row.requested_by != user.user_id and user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="분석 결과 조회 권한이 없습니다.")
    return row


@router.get("/history/{analysis_run_id}", response_model=ProcurementAnalysisResponse)
def analysis_detail(
    analysis_run_id: int,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    row = _owned_run(analysis_run_id, user, db)
    return ProcurementAnalysisResponse.model_validate(
        {**(row.result_json or {}), "analysis_run_id": row.analysis_run_id}
    )


@router.delete("/history/{analysis_run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis_history(
    analysis_run_id: int,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    row = _owned_run(analysis_run_id, user, db)
    ProcurementAnalysisStore(db).delete(row)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/history/{analysis_run_id}/report")
def analysis_report(
    analysis_run_id: int,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    row = _owned_run(analysis_run_id, user, db)
    return Response(
        content=render_report_html(row),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="procurement-analysis-{analysis_run_id}.html"'},
    )


@router.get("/admin/status")
def admin_status(
    _: AdminUser,
    db: Annotated[Session, Depends(get_db)],
):
    return build_admin_status(db)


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
        reranker_status = "disabled"
        if settings.procurement_reranker_enabled:
            try:
                import httpx

                response = httpx.get(
                    f"{settings.procurement_reranker_base_url.rstrip('/')}/health",
                    timeout=5,
                )
                response.raise_for_status()
                reranker_status = "ok"
            except Exception:
                reranker_status = "unavailable"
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
            "reranker_status": reranker_status,
            "reranker_base_url": settings.procurement_reranker_base_url,
        }
    except ProcurementGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"나라장터 분석 환경 확인 실패: {exc}",
        ) from exc
