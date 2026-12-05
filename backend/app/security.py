import os
from datetime import datetime,timezone,timedelta
import jwt
from pwdlib import PasswordHash

password_hash=PasswordHash.recommended()
SECRET_KEY=os.environ["SECRET_KEY"]
ALGORITHM="HS256"
TOKEN_MINUTES=int(os.getenv("TOKEN_MINUTES","60"))

def hash_password(password: str) ->str:
    return password_hash.hash(password)

def verify_password(password:str,hashed:str)->bool:
    return password_hash.verify(password,hashed)

def create_acess_token(user_id:int, role:str) ->str:
    expires=datetime.now(timezone.utc)+timedelta(minutes=TOKEN_MINUTES)
    payload={"sub":str(user_id), "role":role, "exp":expires }
    return jwt.encode(payload,SECRET_KEY,algorithm=ALGORITHM)

def decode_token(token:str) -> dict:
    return  jwt.decode(token,SECRET_KEY,algorithms=[ALGORITHM])

