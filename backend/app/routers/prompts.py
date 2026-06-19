from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import AdminUser
from app.database import get_db
from app.models import ResultType, SystemPrompt
from app.schemas import MessageResponse, PromptOut, PromptUpdate
from app.services.analysis_service import RESULT_INSTRUCTIONS, RESULT_LABELS, RESULT_TYPES

router = APIRouter(prefix="/prompts", tags=["prompts"])


def _ensure_prompts(db: Session, creator_id: int) -> None:
    existing = {p.result_type_code: p for p in db.query(SystemPrompt).all()}
    added = False
    for code in RESULT_TYPES:
        if code in existing:
            continue
        rt = db.get(ResultType, code)
        if rt is None:
            continue
        db.add(
            SystemPrompt(
                result_type_code=code,
                prompt_title=RESULT_LABELS.get(code, rt.type_name),
                prompt_content=RESULT_INSTRUCTIONS.get(code, f"{rt.type_name} 분석을 수행하세요."),
                is_active=True,
                created_by=creator_id,
            )
        )
        added = True
    if added:
        db.commit()


@router.get("", response_model=list[PromptOut])
def list_prompts(current: AdminUser, db: Session = Depends(get_db)):
    _ensure_prompts(db, current.user_id)
    return db.query(SystemPrompt).order_by(SystemPrompt.result_type_code).all()


@router.patch("/{result_type_code}", response_model=MessageResponse)
def update_prompt(
    result_type_code: str,
    payload: PromptUpdate,
    current: AdminUser,
    db: Session = Depends(get_db),
):
    if db.get(ResultType, result_type_code) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="분석 유형 코드가 올바르지 않습니다.")

    _ensure_prompts(db, current.user_id)
    prompt = db.query(SystemPrompt).filter(SystemPrompt.result_type_code == result_type_code).first()
    title = payload.prompt_title or RESULT_LABELS.get(result_type_code, result_type_code)

    if prompt is None:
        prompt = SystemPrompt(
            result_type_code=result_type_code,
            prompt_title=title,
            prompt_content=payload.prompt_content,
            is_active=payload.is_active if payload.is_active is not None else True,
            created_by=current.user_id,
        )
        db.add(prompt)
    else:
        prompt.prompt_title = title
        prompt.prompt_content = payload.prompt_content
        if payload.is_active is not None:
            prompt.is_active = payload.is_active

    db.commit()
    return MessageResponse(message="프롬프트가 저장되었습니다.")
