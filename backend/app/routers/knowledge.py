from threading import Thread

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import KnowledgeChunk, KnowledgeJob
from app.schemas import (
    ChunkSearchResult,
    KnowledgeBuildRequest,
    KnowledgeChunkOut,
    KnowledgeJobOut,
    KnowledgeRebuildRequest,
    KnowledgeSearchTestRequest,
    ProjectKnowledgeCardOut,
)
from app.services.knowledge_service import execute_queued_knowledge, list_project_experience_assets, queue_knowledge, rebuild_project_experience_assets, search_knowledge, search_project_knowledge_cards, update_experience_asset_status

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/build", response_model=KnowledgeJobOut)
def build(payload: KnowledgeBuildRequest, current: CurrentUser, db: Session = Depends(get_db)):
    try:
        job = queue_knowledge(db, payload.document_id, current.user_id)
        Thread(target=execute_queued_knowledge, args=(job.knowledge_job_id,), daemon=True).start()
        return job
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/rebuild", response_model=KnowledgeJobOut)
def rebuild(payload: KnowledgeRebuildRequest, current: CurrentUser, db: Session = Depends(get_db)):
    try:
        job = queue_knowledge(db, payload.document_id, current.user_id)
        Thread(target=execute_queued_knowledge, args=(job.knowledge_job_id,), daemon=True).start()
        return job
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/jobs", response_model=list[KnowledgeJobOut])
def list_jobs(
    _: CurrentUser,
    db: Session = Depends(get_db),
    document_id: int | None = Query(None),
    status: str | None = Query(None),
):
    query = db.query(KnowledgeJob)
    if document_id:
        query = query.filter(KnowledgeJob.document_id == document_id)
    if status:
        query = query.filter(KnowledgeJob.status == status)
    return query.order_by(KnowledgeJob.knowledge_job_id.desc()).all()


@router.get("/jobs/{knowledge_job_id}", response_model=KnowledgeJobOut)
def get_job(knowledge_job_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    job = db.get(KnowledgeJob, knowledge_job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="지식화 작업을 찾을 수 없습니다.")
    return job


@router.get("/jobs/{knowledge_job_id}/chunks", response_model=list[KnowledgeChunkOut])
def list_job_chunks(knowledge_job_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    job = db.get(KnowledgeJob, knowledge_job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="지식화 작업을 찾을 수 없습니다.")
    return (
        db.query(KnowledgeChunk)
        .filter(KnowledgeChunk.knowledge_job_id == knowledge_job_id)
        .order_by(KnowledgeChunk.chunk_no)
        .all()
    )


@router.post("/search-test", response_model=list[ChunkSearchResult])
def search_test(payload: KnowledgeSearchTestRequest, _: CurrentUser, db: Session = Depends(get_db)):
    document_id = (payload.filters or {}).get("document_id")
    hits = search_knowledge(db, payload.query_text, document_id=document_id)
    return [ChunkSearchResult(**hit) for hit in hits]


@router.get("/cards", response_model=list[ProjectKnowledgeCardOut])
def list_project_cards(
    _: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int | None = Query(None),
    query_text: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
):
    cards = search_project_knowledge_cards(
        db,
        query_text or "",
        project_id=project_id,
        preferred_project_id=project_id,
        limit=limit,
    )
    return [ProjectKnowledgeCardOut(**card) for card in cards]

@router.get("/projects/{project_id}/experience")
def get_project_experience(project_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    return list_project_experience_assets(db, project_id)

@router.post("/projects/{project_id}/experience/rebuild")
def rebuild_project_experience(project_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    try:
        result = rebuild_project_experience_assets(db, project_id)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/experience-assets/{asset_type}/{asset_id}")
def update_experience_asset(
    asset_type: str,
    asset_id: int,
    payload: dict,
    _: CurrentUser,
    db: Session = Depends(get_db),
):
    try:
        result = update_experience_asset_status(db, asset_type, asset_id, payload.get("quality_status"))
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
