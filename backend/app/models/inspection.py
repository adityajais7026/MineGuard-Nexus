from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class Inspection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "inspections"

    inspection_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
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
    )
    location_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("mine_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    inspector_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="scheduled", nullable=False, index=True)
    overall_result: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    summary_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    mine = relationship("Mine")
    department = relationship("Department")
    location = relationship("MineLocation")
    inspector = relationship("User", foreign_keys=[inspector_id])
    checklists: Mapped[list["InspectionChecklist"]] = relationship(
        "InspectionChecklist",
        back_populates="inspection",
        cascade="all, delete-orphan",
        order_by="InspectionChecklist.sort_order.asc()",
    )
    findings: Mapped[list["InspectionFinding"]] = relationship(
        "InspectionFinding",
        back_populates="inspection",
        cascade="all, delete-orphan",
    )


class InspectionChecklist(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "inspection_checklists"

    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_text: Mapped[str] = mapped_column(String(300), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    inspection: Mapped["Inspection"] = relationship("Inspection", back_populates="checklists")


class InspectionFinding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "inspection_findings"

    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(30), default="medium", nullable=False)
    is_violation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    photo_attachment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("attachments.id", ondelete="SET NULL"),
        nullable=True,
    )
    corrective_action_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("corrective_actions.id", ondelete="SET NULL"),
        nullable=True,
    )

    inspection: Mapped["Inspection"] = relationship("Inspection", back_populates="findings")
    attachment = relationship("Attachment")
