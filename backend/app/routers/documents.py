from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Document, DocumentType, Project, User
from app.schemas import DocumentOut, DocumentUploadResponse, MessageResponse
from app.services.file_storage import delete_file, save_upload_file

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_document(
    _: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int = Form(...),
    document_type_code: str = Form(...),
    title: str = Form(...),
    uploader_id: int = Form(...),
    description: str | None = Form(None),
    file: UploadFile = File(...),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project_id가 없습니다.")
    if db.get(DocumentType, document_type_code) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="document_type_code가 올바르지 않습니다.")
    if db.get(User, uploader_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="uploader_id가 없습니다.")

    try:
        stored_name, file_path, file_size = await save_upload_file(file)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    document = Document(
        document_type_code=document_type_code,
        project_id=project_id,
        title=title,
        original_file_name=file.filename or stored_name,
        stored_file_name=stored_name,
        file_path=file_path,
        file_size=file_size,
        uploader_id=uploader_id,
        description=description,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return DocumentUploadResponse(document_id=document.document_id, message="파일 업로드가 완료되었습니다.")


@router.get("", response_model=list[DocumentOut])
def list_documents(
    _: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int | None = Query(None),
    document_type_code: str | None = Query(None),
    keyword: str | None = Query(None),
):
    query = db.query(Document)
    if project_id:
        query = query.filter(Document.project_id == project_id)
    if document_type_code:
        query = query.filter(Document.document_type_code == document_type_code)
    if keyword:
        query = query.filter(Document.title.ilike(f"%{keyword}%"))
    return query.order_by(Document.uploaded_at.desc()).all()


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="문서를 찾을 수 없습니다.")
    return document


@router.delete("/{document_id}", response_model=MessageResponse)
def delete_document(document_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="문서를 찾을 수 없습니다.")
    delete_file(document.file_path)
    db.delete(document)
    db.commit()
    return MessageResponse(message="문서가 삭제되었습니다.")
