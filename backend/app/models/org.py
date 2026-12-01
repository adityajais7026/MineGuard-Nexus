from datetime import date
from typing import Optional
import uuid

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class Mine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "mines"

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    mine_type: Mapped[str] = mapped_column(String(50), default="underground", nullable=False)
    state: Mapped[str] = mapped_column(String(80), nullable=False)
    district: Mapped[str] = mapped_column(String(80), nullable=False)
    license_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="active", nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    departments: Mapped[list["Department"]] = relationship(
        "Department",
        back_populates="mine",
        cascade="all, delete-orphan",
    )
    locations: Mapped[list["MineLocation"]] = relationship(
        "MineLocation",
        back_populates="mine",
        cascade="all, delete-orphan",
    )


class Department(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("mine_id", "code", name="uq_department_mine_code"),)

    mine_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    mine: Mapped["Mine"] = relationship("Mine", back_populates="departments")


class MineLocation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "mine_locations"
    __table_args__ = (UniqueConstraint("mine_id", "code", name="uq_location_mine_code"),)

    mine_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(50), default="extraction", nullable=False)
    depth_level_m: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    risk_classification: Mapped[str] = mapped_column(String(30), default="medium", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    mine: Mapped["Mine"] = relationship("Mine", back_populates="locations")
    department: Mapped[Optional["Department"]] = relationship("Department")


class Worker(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workers"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
        index=True,
    )
    employee_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    designation: Mapped[str] = mapped_column(String(100), nullable=False)
    shift: Mapped[str] = mapped_column(String(30), default="day", nullable=False)
    mine_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    location_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mine_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    contact_number: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    emergency_contact: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    safety_training_valid_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    medical_fitness_status: Mapped[str] = mapped_column(String(40), default="fit", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="active", nullable=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user = relationship("User", back_populates="worker_profile")
    mine: Mapped["Mine"] = relationship("Mine")
    department: Mapped[Optional["Department"]] = relationship("Department")
    location: Mapped[Optional["MineLocation"]] = relationship("MineLocation")
