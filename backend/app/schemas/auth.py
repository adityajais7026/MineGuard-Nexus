from datetime import datetime
from typing import Optional
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    description: Optional[str] = None


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    employee_code: Optional[str] = None
    status: str
    mine_id: Optional[uuid.UUID] = None
    department_id: Optional[uuid.UUID] = None
    assigned_location_id: Optional[uuid.UUID] = None
    roles: list[str] = []


class UserMeOut(UserSummary):
    phone: Optional[str] = None
    is_verified: bool
    last_login_at: Optional[datetime] = None
    permissions: list[str] = []
    mine_name: Optional[str] = None
    department_name: Optional[str] = None
    location_name: Optional[str] = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=30)
    mine_id: Optional[uuid.UUID] = None
    department_id: Optional[uuid.UUID] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class DemoLoginRequest(BaseModel):
    role: str = Field(..., min_length=3, max_length=40)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserMeOut


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None
