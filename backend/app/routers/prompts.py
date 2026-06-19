from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import AdminUser
from app.database import get_db
from app.models import ResultType, SystemPrompt, User
from app.schemas import MessageResponse, PromptOut, PromptUpdate
from app.services.analysis_service import RESULT_INSTRUCTIONS, RESULT_LABELS

router = APIRouter(prefix="/prompts", tags=["prompts"])


@router.get("", response_model=list[PromptOut])
def list_prompts(_: AdminUser, db: Session = Depends(get_db)):
    prompts = db.query(SystemPrompt).order_by(SystemPrompt.result_type_code).all()
    if prompts:
        return prompts

    admin = db.query(User).filter(User.username == "admin").first()
    creator_id = admin.user_id if admin else 1
    seeded: list[SystemPrompt] = []
    for rt in db.query(ResultType).order_by(ResultType.result_type_code).all():
        code = rt.result_type_code
        prompt = SystemPrompt(
            result_type_code=code,
            prompt_title=RESULT_LABELS.get(code, rt.type_name),
            prompt_content=RESULT_INSTRUCTIONS.get(code, f"{rt.type_name} 분석을 수행하세요."),
            is_active=True,
            created_by=creator_id,
        )
        db.add(prompt)
        seeded.append(prompt)
    db.commit()
    for p in seeded:
        db.refresh(p)
    return seeded


@router.patch("/{result_type_code}", response_model=MessageResponse)
def update_prompt(result_type_code: str, payload: PromptUpdate, _: AdminUser, db: Session = Depends(get_db)):
    prompt = db.query(SystemPrompt).filter(SystemPrompt.result_type_code == result_type_code).first()
    if prompt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="프롬프트를 찾을 수 없습니다.")
    if payload.prompt_title is not None:
        prompt.prompt_title = payload.prompt_title
    prompt.prompt_content = payload.prompt_content
    if payload.is_active is not None:
        prompt.is_active = payload.is_active
    db.commit()
    return MessageResponse(message="프롬프트가 저장되었습니다.")
