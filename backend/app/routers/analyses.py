from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Analysis, AnalysisVersion, Document
from app.schemas import AnalysisOut, AnalysisRunRequest, AnalysisRunResponse, AnalysisStatusResponse
from app.services.analysis_service import execute_queued_analysis, queue_analysis

router = APIRouter(prefix="/analyses", tags=["analyses"])


@router.post("/run", response_model=AnalysisRunResponse)
def run(
    payload: AnalysisRunRequest,
    current: CurrentUser,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    try:
        analysis = queue_analysis(db, payload.document_id, current.user_id, payload.memo)
        background_tasks.add_task(execute_queued_analysis, analysis.analysis_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AnalysisRunResponse(
        analysis_id=analysis.analysis_id,
        analysis_version_id=None,
        status=analysis.status,
    )


@router.get("/{analysis_id}/status", response_model=AnalysisStatusResponse)
def get_status(analysis_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    analysis = db.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 작업을 찾을 수 없습니다.")

    latest_version_id = db.scalar(
        select(AnalysisVersion.analysis_version_id)
        .where(AnalysisVersion.analysis_id == analysis_id)
        .order_by(AnalysisVersion.version_no.desc())
        .limit(1)
    )
    return AnalysisStatusResponse(
        status=analysis.status,
        message=f"현재 상태: {analysis.status}",
        analysis_version_id=latest_version_id,
    )


@router.post("/{analysis_id}/cancel", response_model=AnalysisStatusResponse)
def cancel_analysis(analysis_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    analysis = db.get(Analysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 작업을 찾을 수 없습니다.")
    if analysis.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="중단할 수 없는 상태입니다.")
    analysis.status = "CANCELLED"
    db.commit()
    return AnalysisStatusResponse(status=analysis.status, message="분석을 중단했습니다.")


@router.get("", response_model=list[AnalysisOut])
def list_analyses(
    _: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int | None = Query(None),
    document_id: int | None = Query(None),
):
    query = db.query(Analysis)
    if document_id:
        query = query.filter(Analysis.document_id == document_id)
    if project_id:
        query = query.join(Document).filter(Document.project_id == project_id)

    analyses = query.order_by(Analysis.requested_at.desc()).all()
    result: list[AnalysisOut] = []
    for item in analyses:
        version_count = db.scalar(
            select(func.count(AnalysisVersion.analysis_version_id)).where(AnalysisVersion.analysis_id == item.analysis_id)
        )
        result.append(
            AnalysisOut(
                analysis_id=item.analysis_id,
                document_id=item.document_id,
                requested_by=item.requested_by,
                requested_at=item.requested_at,
                status=item.status,
                memo=item.memo,
                version_count=version_count or 0,
            )
        )
    return result
