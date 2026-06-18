from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import create_access_token, verify_password
from app.database import get_db
from app.models import User
from app.schemas import LoginRequest, LoginResponse, LogoutRequest, MessageResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == payload.username).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="미등록 계정입니다.")
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="비밀번호가 일치하지 않습니다.")
    if user.status == "PENDING":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="관리자 승인 대기 중입니다.")
    if user.status == "REJECTED":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="반려된 계정입니다.")
    if user.status == "INACTIVE":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="비활성 처리된 계정입니다.")

    user.last_login_at = datetime.now(UTC)
    db.commit()
    token = create_access_token(user.user_id, user.username, user.role)
    return LoginResponse(
        user_id=user.user_id,
        username=user.username,
        name=user.name,
        email=user.email,
        phone=user.phone,
        role=user.role,
        status=user.status,
        message="로그인 성공",
        access_token=token,
    )


@router.post("/logout", response_model=MessageResponse)
def logout(_: LogoutRequest):
    return MessageResponse(message="로그아웃 되었습니다.")
