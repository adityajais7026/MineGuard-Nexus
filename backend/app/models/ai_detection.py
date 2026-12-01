from datetime import datetime
from typing import Any, Optional
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class AIDetectionEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ai_detection_events"

    event_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(30), default="image_upload", nullable=False)
    camera_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    media_path: Mapped[str] = mapped_column(String(500), nullable=False)
    annotated_media_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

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
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    detections_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    detected_classes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    violation_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    violation_summary: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    max_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    review_status: Mapped[str] = mapped_column(String(30), default="pending_review", nullable=False, index=True)
    review_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    mine = relationship("Mine")
    location = relationship("MineLocation")
    uploader = relationship("User", foreign_keys=[uploaded_by])
    reviewer = relationship("User", foreign_keys=[reviewed_by])
