from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class EnvironmentalSensor(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "environmental_sensors"

    sensor_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    parameter_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    mine_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    location_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mine_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    data_source: Mapped[str] = mapped_column(String(30), default="simulated", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="online", nullable=False)
    last_reading_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    mine = relationship("Mine")
    location = relationship("MineLocation")
    readings: Mapped[list["EnvironmentalReading"]] = relationship(
        "EnvironmentalReading",
        back_populates="sensor",
        cascade="all, delete-orphan",
    )


class AlertThreshold(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "alert_thresholds"

    parameter_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    mine_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    warning_min: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    warning_max: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    critical_min: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    critical_max: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    regulatory_reference: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class EnvironmentalReading(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "environmental_readings"
    __table_args__ = (
        Index("ix_env_readings_sensor_time", "sensor_id", "recorded_at"),
        Index("ix_env_readings_alert_level", "alert_level"),
    )

    sensor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("environmental_sensors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    mine_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    location_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mine_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    parameter_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    alert_level: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source_protocol: Mapped[str] = mapped_column(String(30), default="simulator", nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    sensor: Mapped["EnvironmentalSensor"] = relationship("EnvironmentalSensor", back_populates="readings")
