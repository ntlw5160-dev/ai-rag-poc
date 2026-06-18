from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Analysis, AnalysisVersion, ReanalysisRequest
from app.schemas import (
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
from app.services.analysis_service import get_results_for_version, manual_edit_results, run_reanalysis

router_results = APIRouter(prefix="/analysis-results", tags=["analysis-results"])
router_versions = APIRouter(prefix="/analysis-versions", tags=["analysis-versions"])
router_reanalysis = APIRouter(prefix="/reanalysis-requests", tags=["reanalysis-requests"])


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
    return AnalysisResultsResponse(
        analysis_version_id=analysis_version_id,
        results=[AnalysisResultItem(**item) for item in results],
    )


@router_results.post("/manual-edit", response_model=ManualEditResponse)
def save_manual_edit(payload: ManualEditRequest, _: CurrentUser, db: Session = Depends(get_db)):
    try:
        version = manual_edit_results(
            db,
            payload.analysis_id,
            payload.created_by,
            payload.version_memo,
            payload.result_htmls,
            payload.change_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ManualEditResponse(analysis_version_id=version.analysis_version_id, message="수정 결과가 새 버전으로 저장되었습니다.")


@router_reanalysis.post("", response_model=ReanalysisRequestOut)
def create_reanalysis_request(payload: ReanalysisRequestCreate, _: CurrentUser, db: Session = Depends(get_db)):
    if not payload.reason.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="재분석 사유를 입력하세요.")
    analysis = db.get(Analysis, payload.analysis_id)
    if analysis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 작업을 찾을 수 없습니다.")

    req = ReanalysisRequest(
        analysis_id=payload.analysis_id,
        requested_by=payload.requested_by,
        reason=payload.reason,
        status="PENDING",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return ReanalysisRequestOut(request_id=req.request_id, status=req.status)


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
