from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import Consent, User
from ..schemas import LoginIn, ProfileIn, RegisterIn
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def user_out(user: User) -> dict:
    return {
        "id": user.id, "email": user.email, "name": user.name, "headline": user.headline,
        "avatar_color": user.avatar_color, "created_at": user.created_at.isoformat(),
    }


@router.post("/register")
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    if "@" not in email:
        raise HTTPException(400, "请输入有效的邮箱地址")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "该邮箱已注册，请直接登录")
    user = User(email=email, name=payload.name.strip(), password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    db.add(Consent(user_id=user.id))
    db.commit()
    return {"token": create_access_token(user.id), "user": user_out(user)}


@router.post("/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "邮箱或密码不正确")
    return {"token": create_access_token(user.id), "user": user_out(user)}


@router.post("/demo")
def demo_login(db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == settings.demo_email).first()
    if not user:
        user = User(email=settings.demo_email, name="林小满", password_hash=hash_password(settings.demo_password), headline="把每一次开会，都变成一次表达练习")
        db.add(user)
        db.flush()
        db.add(Consent(user_id=user.id))
        db.commit()
    return {"token": create_access_token(user.id), "user": user_out(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.patch("/me")
def update_me(payload: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    for field in ("name", "headline", "avatar_color"):
        val = getattr(payload, field)
        if val is not None:
            setattr(user, field, val.strip())
    db.commit()
    db.refresh(user)
    return user_out(user)
