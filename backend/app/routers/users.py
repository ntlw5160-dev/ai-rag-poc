from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import AdminUser, CurrentUser, hash_password
from app.database import get_db
from app.models import User
from app.schemas import MessageResponse, UserOut, UserRegisterRequest, UserRegisterResponse, UserStatusUpdate, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/register", response_model=UserRegisterResponse)
def register_user(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="이미 사용 중인 아이디입니다.")
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="이미 사용 중인 이메일입니다.")

    try:
        user = User(
            username=payload.username,
            password_hash=hash_password(payload.password),
            name=payload.name,
            email=payload.email,
            phone=payload.phone,
            role="USER",
            status="APPROVED",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"회원가입 저장 실패: {exc}",
        ) from exc

    return UserRegisterResponse(user_id=user.user_id, status=user.status, message="사용자 등록이 완료되었습니다.")


@router.get("", response_model=list[UserOut])
def list_users(
    _: AdminUser,
    db: Session = Depends(get_db),
    status: str | None = Query(None),
    keyword: str | None = Query(None),
):
    query = db.query(User)
    if status:
        query = query.filter(User.status == status)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter((User.username.ilike(like)) | (User.name.ilike(like)) | (User.email.ilike(like)))
    return query.order_by(User.created_at.desc()).all()


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, current: CurrentUser, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사용자를 찾을 수 없습니다.")
    if current.role != "ADMIN" and current.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="권한이 없습니다.")
    return user


@router.patch("/{user_id}/status", response_model=MessageResponse)
def update_user_status(user_id: int, payload: UserStatusUpdate, _: AdminUser, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사용자를 찾을 수 없습니다.")
    user.status = payload.status
    db.commit()
    return MessageResponse(message="사용자 상태가 변경되었습니다.")


@router.patch("/{user_id}", response_model=MessageResponse)
def update_user(user_id: int, payload: UserUpdate, current: CurrentUser, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="사용자를 찾을 수 없습니다.")
    if current.role != "ADMIN" and current.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="권한이 없습니다.")

    if payload.name is not None:
        user.name = payload.name
    if payload.email is not None:
        user.email = payload.email
    if payload.phone is not None:
        user.phone = payload.phone
    if payload.role is not None and current.role == "ADMIN":
        user.role = payload.role
    if payload.status is not None and current.role == "ADMIN":
        user.status = payload.status
    if payload.password:
        user.password_hash = hash_password(payload.password)

    db.commit()
    return MessageResponse(message="사용자 정보가 수정되었습니다.")
