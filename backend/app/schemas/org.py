from datetime import date, datetime
from typing import Any, Optional
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class MineCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    name: str = Field(..., min_length=2, max_length=150)
    mine_type: str = Field(default="underground", pattern="^(underground|opencast|mixed)$")
    state: str = Field(..., min_length=2, max_length=80)
    district: str = Field(..., min_length=2, max_length=80)
    license_number: Optional[str] = Field(default=None, max_length=100)


class MineUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    mine_type: Optional[str] = Field(default=None, pattern="^(underground|opencast|mixed)$")
    state: Optional[str] = Field(default=None, min_length=2, max_length=80)
    district: Optional[str] = Field(default=None, min_length=2, max_length=80)
    license_number: Optional[str] = Field(default=None, max_length=100)
    status: Optional[str] = Field(default=None, pattern="^(active|inactive|suspended)$")


class MineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    mine_type: str
    state: str
    district: str
    license_number: Optional[str] = None
    status: str
    is_demo: bool
    created_at: datetime


class DepartmentCreate(BaseModel):
    mine_id: uuid.UUID
    code: str = Field(..., min_length=2, max_length=40)
    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = None


class DepartmentUpdate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=2, max_length=40)
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = None
    is_active: Optional[bool] = None


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mine_id: uuid.UUID
    code: str
    name: str
    description: Optional[str] = None
    is_active: bool


class MineLocationCreate(BaseModel):
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=150)
    zone_type: str = Field(default="extraction", max_length=50)
    depth_level_m: Optional[int] = None
    risk_classification: str = Field(default="medium", pattern="^(low|medium|high|critical)$")


class MineLocationUpdate(BaseModel):
    department_id: Optional[uuid.UUID] = None
    code: Optional[str] = Field(default=None, min_length=2, max_length=50)
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    zone_type: Optional[str] = Field(default=None, max_length=50)
    depth_level_m: Optional[int] = None
    risk_classification: Optional[str] = Field(default=None, pattern="^(low|medium|high|critical)$")
    is_active: Optional[bool] = None


class MineLocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    code: str
    name: str
    zone_type: str
    depth_level_m: Optional[int] = None
    risk_classification: str
    is_active: bool


class AdminUserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=150)
    phone: Optional[str] = None
    employee_code: Optional[str] = None
    mine_id: Optional[uuid.UUID] = None
    department_id: Optional[uuid.UUID] = None
    assigned_location_id: Optional[uuid.UUID] = None
    role_codes: list[str] = Field(..., min_length=1)


class AdminUserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: Optional[str] = None
    employee_code: Optional[str] = None
    status: Optional[str] = Field(default=None, pattern="^(active|suspended|inactive)$")
    mine_id: Optional[uuid.UUID] = None
    department_id: Optional[uuid.UUID] = None
    assigned_location_id: Optional[uuid.UUID] = None
    role_codes: Optional[list[str]] = None


class WorkerCreate(BaseModel):
    user_id: Optional[uuid.UUID] = None
    employee_id: str = Field(..., min_length=2, max_length=50)
    full_name: str = Field(..., min_length=2, max_length=150)
    designation: str = Field(..., min_length=2, max_length=100)
    shift: str = Field(default="day", pattern="^(day|evening|night)$")
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    contact_number: Optional[str] = Field(default=None, max_length=30)
    emergency_contact: Optional[str] = Field(default=None, max_length=120)
    safety_training_valid_until: Optional[date] = None
    medical_fitness_status: str = Field(default="fit", pattern="^(fit|restricted|unfit|pending)$")


class WorkerUpdate(BaseModel):
    user_id: Optional[uuid.UUID] = None
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    designation: Optional[str] = Field(default=None, min_length=2, max_length=100)
    shift: Optional[str] = Field(default=None, pattern="^(day|evening|night)$")
    mine_id: Optional[uuid.UUID] = None
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    contact_number: Optional[str] = Field(default=None, max_length=30)
    emergency_contact: Optional[str] = Field(default=None, max_length=120)
    safety_training_valid_until: Optional[date] = None
    medical_fitness_status: Optional[str] = Field(default=None, pattern="^(fit|restricted|unfit|pending)$")
    status: Optional[str] = Field(default=None, pattern="^(active|inactive|on_leave)$")


class WorkerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    employee_id: str
    full_name: str
    designation: str
    shift: str
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    contact_number: Optional[str] = None
    emergency_contact: Optional[str] = None
    safety_training_valid_until: Optional[date] = None
    medical_fitness_status: str
    status: str
    is_demo: bool
    mine_name: Optional[str] = None
    department_name: Optional[str] = None
    location_name: Optional[str] = None


class SystemSettingUpdate(BaseModel):
    value_json: dict[str, Any]
    description: Optional[str] = None
