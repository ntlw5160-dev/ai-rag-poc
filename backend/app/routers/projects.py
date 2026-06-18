from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Document, Project, User
from app.schemas import MessageResponse, ProjectCreate, ProjectDetailOut, ProjectOut, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut)
def create_project(payload: ProjectCreate, _: CurrentUser, db: Session = Depends(get_db)):
    creator = db.get(User, payload.created_by)
    if creator is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="created_by 사용자를 찾을 수 없습니다.")

    project = Project(project_name=payload.project_name, description=payload.description, created_by=payload.created_by)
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
        project.project_name = payload.project_name
    if payload.description is not None:
        project.description = payload.description
    db.commit()
    return MessageResponse(message="사업 정보가 수정되었습니다.")
