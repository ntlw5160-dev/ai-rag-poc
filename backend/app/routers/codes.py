from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import ChangeType, DocumentType, ResultType
from app.schemas import CodeItem

from app.services.analysis_service import RESULT_LABELS

router = APIRouter(prefix="/codes", tags=["codes"])


@router.get("/document-types", response_model=list[CodeItem])
def document_types(_: CurrentUser, db: Session = Depends(get_db)):
    rows = db.query(DocumentType).all()
    return [CodeItem(code=r.document_type_code, name=r.type_name, description=r.description) for r in rows]


@router.get("/result-types", response_model=list[CodeItem])
def result_types(_: CurrentUser, db: Session = Depends(get_db)):
    rows = db.query(ResultType).all()
    return [
        CodeItem(
            code=r.result_type_code,
            name=RESULT_LABELS.get(r.result_type_code, r.type_name),
            description=r.description,
        )
        for r in rows
    ]


@router.get("/change-types", response_model=list[CodeItem])
def change_types(_: CurrentUser, db: Session = Depends(get_db)):
    rows = db.query(ChangeType).all()
    return [CodeItem(code=r.change_type_code, name=r.type_name, description=r.description) for r in rows]
