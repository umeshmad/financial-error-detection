import jwt
from fastapi import Depends,HTTPException
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
from sqlalchemy.orm import Session

from . import models
from .database import get_db
from .security import decode_token

bearer=HTTPBearer(auto_error=False)

def get_current_user(creds:HTTPAuthorizationCredentials | None=Depends(bearer),db:Session=Depends(get_db))->models.User:
    error=HTTPException(401,"Not authenticated.", headers={"WWW-Authenticate": "Bearer"})

    if creds is None:
        raise error
    try:
        user_id=int(decode_token(creds.credentials)["sub"])
    except(jwt.PyJWTError,KeyError,ValueError):
        raise error
    user=db.get(models.User, user_id)
    if user is None or not user.is_active:
        raise error
    return user

