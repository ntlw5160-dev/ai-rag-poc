from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import (
    Analysis,
    AnalysisResult,
    AnalysisVersion,
    BidChecklistItem,
    DifferentiationPattern,
    Document,
    KnowledgeChunk,
    KnowledgeJob,
    Project,
    ProjectKnowledgeCard,
    ProposalResponse,
    RagSearchLog,
    ReferenceProject,
    RequirementEvidence,
    RequirementResponseMapping,
    RfpIssue,
    RfpRequirement,
    RiskPattern,
    StrategyPattern,
    VectorEmbedding,
)
from app.schemas import MessageResponse, ProjectCreate, ProjectDetailOut, ProjectOut, ProjectUpdate
from app.services.file_storage import delete_file

router = APIRouter(prefix="/projects", tags=["projects"])


def _normalize_project_name(name: str) -> str:
    return " ".join((name or "").split()).strip()


def _find_project_by_name(db: Session, project_name: str, exclude_project_id: int | None = None) -> Project | None:
    normalized = _normalize_project_name(project_name)
    query = db.query(Project).filter(Project.project_name == normalized)
    if exclude_project_id is not None:
        query = query.filter(Project.project_id != exclude_project_id)
    return query.first()


@router.post("", response_model=ProjectOut)
def create_project(payload: ProjectCreate, current: CurrentUser, db: Session = Depends(get_db)):
    project_name = _normalize_project_name(payload.project_name)
    if not project_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="프로젝트명을 입력하세요.")
    if _find_project_by_name(db, project_name):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 같은 프로젝트명이 있습니다.")
    project = Project(project_name=project_name, description=payload.description, created_by=current.user_id)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectOut])
def list_projects(_: CurrentUser, db: Session = Depends(get_db), keyword: str | None = Query(None)):
    query = db.query(Project)
    if keyword:
        query = query.filter(Project.project_name.ilike(f"%{keyword}%"))
    return query.order_by(Project.created_at.desc()).all()


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_project(project_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="프로젝트를 찾을 수 없습니다.")
    documents = db.query(Document).filter(Document.project_id == project_id).all()
    return ProjectDetailOut(
        project_id=project.project_id,
        project_name=project.project_name,
        description=project.description,
        created_by=project.created_by,
        created_at=project.created_at,
        documents=documents,
    )


@router.patch("/{project_id}", response_model=MessageResponse)
def update_project(project_id: int, payload: ProjectUpdate, _: CurrentUser, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="프로젝트를 찾을 수 없습니다.")
    if payload.project_name is not None:
        project_name = _normalize_project_name(payload.project_name)
        if not project_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="프로젝트명을 입력하세요.")
        if _find_project_by_name(db, project_name, exclude_project_id=project_id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 같은 프로젝트명이 있습니다.")
        project.project_name = project_name
    if payload.description is not None:
        project.description = payload.description
    db.commit()
    return MessageResponse(message="프로젝트 정보가 수정되었습니다.")


def _delete_project_documents(db: Session, document_ids: list[int]) -> None:
    if not document_ids:
        return

    analysis_ids = db.scalars(select(Analysis.analysis_id).where(Analysis.document_id.in_(document_ids))).all()
    version_ids: list[int] = []
    if analysis_ids:
        version_ids = db.scalars(
            select(AnalysisVersion.analysis_version_id).where(AnalysisVersion.analysis_id.in_(analysis_ids))
        ).all()
        db.execute(delete(RagSearchLog).where(RagSearchLog.analysis_id.in_(analysis_ids)))

    if version_ids:
        requirement_ids = db.scalars(
            select(RfpRequirement.rfp_requirement_id).where(RfpRequirement.analysis_version_id.in_(version_ids))
        ).all()
        if requirement_ids:
            db.execute(delete(RequirementEvidence).where(RequirementEvidence.rfp_requirement_id.in_(requirement_ids)))
        db.execute(delete(RfpRequirement).where(RfpRequirement.analysis_version_id.in_(version_ids)))
        db.execute(delete(BidChecklistItem).where(BidChecklistItem.analysis_version_id.in_(version_ids)))
        db.execute(delete(RfpIssue).where(RfpIssue.analysis_version_id.in_(version_ids)))
        for version_id in version_ids:
            db.execute(text("DELETE FROM rfp_decision_items WHERE analysis_version_id = :version_id"), {"version_id": version_id})
        db.execute(delete(AnalysisResult).where(AnalysisResult.analysis_version_id.in_(version_ids)))
        db.execute(delete(AnalysisVersion).where(AnalysisVersion.analysis_version_id.in_(version_ids)))

    if analysis_ids:
        for analysis_id in analysis_ids:
            db.execute(text("DELETE FROM reanalysis_requests WHERE analysis_id = :analysis_id"), {"analysis_id": analysis_id})
        db.execute(delete(Analysis).where(Analysis.analysis_id.in_(analysis_ids)))

    chunk_ids = db.scalars(select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.document_id.in_(document_ids))).all()
    if chunk_ids:
        db.execute(delete(RagSearchLog).where(RagSearchLog.chunk_id.in_(chunk_ids)))
        db.execute(delete(VectorEmbedding).where(VectorEmbedding.chunk_id.in_(chunk_ids)))
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.chunk_id.in_(chunk_ids)))

    job_ids = db.scalars(select(KnowledgeJob.knowledge_job_id).where(KnowledgeJob.document_id.in_(document_ids))).all()
    if job_ids:
        db.execute(delete(KnowledgeJob).where(KnowledgeJob.knowledge_job_id.in_(job_ids)))

    db.execute(delete(ProjectKnowledgeCard).where(ProjectKnowledgeCard.document_id.in_(document_ids)))
    db.execute(delete(ProposalResponse).where(ProposalResponse.document_id.in_(document_ids)))
    db.execute(delete(StrategyPattern).where(StrategyPattern.source_document_id.in_(document_ids)))
    db.execute(delete(RiskPattern).where(RiskPattern.source_document_id.in_(document_ids)))
    db.execute(delete(DifferentiationPattern).where(DifferentiationPattern.source_document_id.in_(document_ids)))
    db.execute(delete(Document).where(Document.document_id.in_(document_ids)))


@router.delete("/{project_id}", response_model=MessageResponse)
def delete_project(project_id: int, _: CurrentUser, db: Session = Depends(get_db), force: bool = Query(False)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="프로젝트를 찾을 수 없습니다.")

    documents = db.scalars(select(Document).where(Document.project_id == project_id)).all()
    if documents and not force:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="프로젝트 내에 문서가 있습니다. 삭제 하겠습니까?")

    file_paths = [document.file_path for document in documents]
    document_ids = [document.document_id for document in documents]

    _delete_project_documents(db, document_ids)
    db.execute(delete(RequirementResponseMapping).where(RequirementResponseMapping.project_id == project_id))
    db.execute(
        delete(ReferenceProject).where(
            (ReferenceProject.source_project_id == project_id) | (ReferenceProject.target_project_id == project_id)
        )
    )
    db.execute(delete(ProjectKnowledgeCard).where(ProjectKnowledgeCard.project_id == project_id))
    db.execute(delete(ProposalResponse).where(ProposalResponse.project_id == project_id))
    db.execute(delete(StrategyPattern).where(StrategyPattern.project_id == project_id))
    db.execute(delete(RiskPattern).where(RiskPattern.project_id == project_id))
    db.execute(delete(DifferentiationPattern).where(DifferentiationPattern.project_id == project_id))
    db.delete(project)
    db.commit()

    for file_path in file_paths:
        try:
            delete_file(file_path)
        except Exception:
            pass
    return MessageResponse(message="프로젝트가 삭제되었습니다.")
