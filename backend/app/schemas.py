from datetime import datetime
from pydantic import BaseModel,ConfigDict,EmailStr,Field

class RegisterIn(BaseModel):
    full_name:str=Field(min_length=2, max_length=120)
    email:EmailStr
    password:str=Field(min_length=8, max_length=128)

class LoginIn(BaseModel):
    email:EmailStr
    password:str=Field(min_length=8, max_length=128)

class UserOut(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:int
    email:str
    full_name:str
    role:str
    created_at:datetime

class TokenOut(BaseModel):
    access_token:str
    token_type:str="bearer"
    user:UserOut
    