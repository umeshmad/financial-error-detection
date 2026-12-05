from datetime import datetime
from sqlalchemy import Boolean, String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base

class User(Base):
    __tablename__="users"

    id:Mapped[int]=mapped_column(primary_key=True)
    email:Mapped[str]=mapped_column(String(225),unique=True,index=True)
    full_name:Mapped[str]=mapped_column(String(500))
    hashed_password:Mapped[str]=mapped_column(String(200))
    role:Mapped[str]=mapped_column(String(225),default="Accountant")
    is_Active:Mapped[bool]=mapped_column(Boolean,default=True)
    created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.now())

