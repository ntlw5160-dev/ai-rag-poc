import logging
from datetime import UTC, datetime
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Analysis, AnalysisVersion, ReanalysisRequest
from app.schemas import (
    AnalysisKnowledgeEvidence,
    AnalysisResultItem,
    AnalysisResultsResponse,
    AnalysisVersionDetailOut,
    AnalysisVersionOut,
    ManualEditRequest,
    ManualEditResponse,
    ReanalysisRequestCreate,
    ReanalysisRequestOut,
    ReanalysisRunRequest,
    ReanalysisRunResponse,
)
from app.services.analysis_service import execute_queued_reanalysis, get_knowledge_evidence_for_version, get_results_for_version, manual_edit_results, run_reanalysis

router_results = APIRouter(prefix="/analysis-results", tags=["analysis-results"])
router_versions = APIRouter(prefix="/analysis-versions", tags=["analysis-versions"])
router_reanalysis = APIRouter(prefix="/reanalysis-requests", tags=["reanalysis-requests"])
logger = logging.getLogger("uvicorn.error")


@router_results.get("", response_model=AnalysisResultsResponse)
def get_analysis_results(
    _: CurrentUser,
    db: Session = Depends(get_db),
    analysis_version_id: int = Query(...),
):
    version = db.get(AnalysisVersion, analysis_version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 버전을 찾을 수 없습니다.")
    results = get_results_for_version(db, analysis_version_id)
    try:
        evidence = get_knowledge_evidence_for_version(db, analysis_version_id)
        evidence_items = [AnalysisKnowledgeEvidence(**item) for item in evidence]
    except Exception:
        logger.exception("Failed to serialize knowledge evidence for analysis_version_id=%s", analysis_version_id)
        evidence_items = []
    return AnalysisResultsResponse(
        analysis_version_id=analysis_version_id,
        results=[AnalysisResultItem(**item) for item in results],
        knowledge_evidence=evidence_items,
    )


@router_results.post("/manual-edit", response_model=ManualEditResponse)
def save_manual_edit(payload: ManualEditRequest, current: CurrentUser, db: Session = Depends(get_db)):
    try:
        version = manual_edit_results(
            db,
            payload.analysis_id,
            current.user_id,
            payload.version_memo,
            payload.result_htmls,
            payload.change_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ManualEditResponse(analysis_version_id=version.analysis_version_id, message="수정 결과가 새 버전으로 저장되었습니다.")


@router_reanalysis.post("", response_model=ReanalysisRequestOut)
def create_reanalysis_request(payload: ReanalysisRequestCreate, current: CurrentUser, db: Session = Depends(get_db)):
    if not payload.reason.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="재분석 사유를 입력하세요.")
    analysis = db.get(Analysis, payload.analysis_id)
    if analysis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 작업을 찾을 수 없습니다.")

    req = ReanalysisRequest(
        analysis_id=payload.analysis_id,
        requested_by=current.user_id,
        reason=payload.reason,
        status="PENDING",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    Thread(target=execute_queued_reanalysis, args=(req.request_id,), daemon=True).start()
    return ReanalysisRequestOut(request_id=req.request_id, status=req.status)
@router_reanalysis.get("/{request_id}/status")
def get_reanalysis_status(request_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    request = db.get(ReanalysisRequest, request_id)
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reanalysis request was not found.")
    analysis = db.get(Analysis, request.analysis_id)
    requested_at = request.requested_at
    if requested_at and requested_at.tzinfo is None:
        requested_at = requested_at.replace(tzinfo=UTC)
    elapsed_seconds = max(0, int((datetime.now(UTC) - requested_at).total_seconds())) if requested_at else None
    latest_version = (
        db.query(AnalysisVersion)
        .filter(AnalysisVersion.analysis_id == request.analysis_id)
        .order_by(AnalysisVersion.version_no.desc())
        .first()
    )
    is_finished = request.status in {"COMPLETED", "FAILED", "CANCELLED"}
    return {
        "request_id": request.request_id,
        "analysis_id": request.analysis_id,
        "status": request.status,
        "elapsed_seconds": elapsed_seconds,
        "is_finished": is_finished,
        "analysis_version_id": latest_version.analysis_version_id if is_finished and latest_version else None,
        "error_message": analysis.error_message if analysis else None,

    }

@router_reanalysis.post("/{request_id}/run", response_model=ReanalysisRunResponse)
def run_reanalysis_request(
    request_id: int,
    payload: ReanalysisRunRequest,
    _: CurrentUser,
    db: Session = Depends(get_db),
):
    req = db.get(ReanalysisRequest, request_id)
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="재분석 요청을 찾을 수 없습니다.")
    try:
        version = run_reanalysis(db, req, payload.version_memo)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ReanalysisRunResponse(analysis_version_id=version.analysis_version_id, status="COMPLETED")


@router_versions.get("", response_model=list[AnalysisVersionOut])
def list_versions(
    _: CurrentUser,
    db: Session = Depends(get_db),
    analysis_id: int = Query(...),
):
    return (
        db.query(AnalysisVersion)
        .filter(AnalysisVersion.analysis_id == analysis_id)
        .order_by(AnalysisVersion.version_no.desc())
        .all()
    )


@router_versions.get("/{analysis_version_id}", response_model=AnalysisVersionDetailOut)
def get_version_detail(analysis_version_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    version = db.get(AnalysisVersion, analysis_version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 버전을 찾을 수 없습니다.")
    results = get_results_for_version(db, analysis_version_id)
    return AnalysisVersionDetailOut(
        analysis_version_id=version.analysis_version_id,
        analysis_id=version.analysis_id,
        version_no=version.version_no,
        change_type_code=version.change_type_code,
        change_reason=version.change_reason,
        version_memo=version.version_memo,
        created_by=version.created_by,
        created_at=version.created_at,
        results=[AnalysisResultItem(**item) for item in results],
    )
