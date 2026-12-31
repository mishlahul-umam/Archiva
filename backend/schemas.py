from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import datetime

from models import UserRole

MIN_PASSWORD_LENGTH = 8  # The same as in create_superuser.py

class UserBase(BaseModel):
    username: str
    email: str  # Validated on input only: a stored address must never make a response fail
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    role: Optional[str] = "Viewer"  # Also validated on input only

class UserCreate(UserBase):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH)
    role: UserRole = UserRole.VIEWER

class UserUpdate(BaseModel):
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=MIN_PASSWORD_LENGTH)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None

class UserLogin(BaseModel):
    username: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    username: Optional[str] = None

class UserResponse(UserBase):
    id: int
    is_active: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class AuditLogResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    username: Optional[str] = None # Helper field
    action: str
    details: Optional[str] = None
    timestamp: datetime

    class Config:
        from_attributes = True
