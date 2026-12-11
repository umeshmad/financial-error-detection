from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..import models,schemas
from ..database import get_db
from ..deps import get_current_user
from ..security import create_acess_token,hash_password,verify_password

router = APIRouter(prefix="/api/auth")

# to avaoid timming attack
_DUMMY_HASH=hash_password("not-a-real-password")

@router.post("/register", response_model=schemas.UserOut, status_code=201)
def register(data: schemas.RegisterIn, db: Session = Depends(get_db)):
    email=data.email.lower()
    if db.scalar(select(models.User).where(models.User.email==email)):
        raise HTTPException(409,"An account with this email already exists")
    is_first_user=db.scalar(select(func.count(models.User.id))) == 0
    user=models.User(
        email=email,
        full_name=data.full_name.strip(),
        hashed_password=hash_password(data.password),
        role="admin" if is_first_user else "accountant",
    )
    db.add(user)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"An account with this email already exists.")
    db.refresh(user)
    return user

@router.post("/login",response_model=schemas.TokenOut)
def login(data:schemas.LoginIn, db:Session=Depends(get_db)):
    user=db.scalar(select(models.User).where(models.User.email==data.email.lower()))
    hashed=user.hashed_password if user else _DUMMY_HASH
    password_Ok=verify_password(data.password,hashed)
    if user is None or not password_Ok or not user.is_active:
        raise HTTPException(401,"Incorrect email or password.")
    token=create_acess_token(user.id,user.role)
    return schemas.TokenOut(access_token=token, user=user)

@router.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return current_user


