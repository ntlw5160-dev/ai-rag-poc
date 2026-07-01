from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Document, Project
from app.schemas import MessageResponse, ProjectCreate, ProjectDetailOut, ProjectOut, ProjectUpdate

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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사업을 찾을 수 없습니다.")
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사업을 찾을 수 없습니다.")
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
    return MessageResponse(message="사업 정보가 수정되었습니다.")


@router.delete("/{project_id}", response_model=MessageResponse)
def delete_project(project_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사업을 찾을 수 없습니다.")
    document_count = db.query(Document).filter(Document.project_id == project_id).count()
    if document_count:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="문서가 등록된 프로젝트는 삭제할 수 없습니다. 문서를 먼저 삭제하세요.")
    db.delete(project)
    db.commit()
    return MessageResponse(message="프로젝트가 삭제되었습니다.")
