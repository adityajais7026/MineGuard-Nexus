from datetime import date, datetime
from typing import Optional
import uuid

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class ComplianceRequirement(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "compliance_requirements"

    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    regulatory_category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    authority_reference: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    frequency: Mapped[str] = mapped_column(String(40), default="quarterly", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    records: Mapped[list["ComplianceRecord"]] = relationship(
        "ComplianceRecord",
        back_populates="requirement",
        cascade="all, delete-orphan",
    )


class ComplianceRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "compliance_records"

    requirement_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("compliance_requirements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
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
    responsible_officer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(40), default="pending_evidence", nullable=False, index=True)
    last_review_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    next_review_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    requirement: Mapped["ComplianceRequirement"] = relationship("ComplianceRequirement", back_populates="records")
    mine = relationship("Mine")
    department = relationship("Department")
    responsible_officer = relationship("User", foreign_keys=[responsible_officer_id])
    reviewer = relationship("User", foreign_keys=[reviewed_by])
    evidence_items: Mapped[list["ComplianceEvidence"]] = relationship(
        "ComplianceEvidence",
        back_populates="record",
        cascade="all, delete-orphan",
    )


class ComplianceEvidence(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "compliance_evidence"

    compliance_record_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("compliance_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    submitted_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attachment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("attachments.id", ondelete="SET NULL"),
        nullable=True,
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    record: Mapped["ComplianceRecord"] = relationship("ComplianceRecord", back_populates="evidence_items")
    submitter = relationship("User", foreign_keys=[submitted_by])
    attachment = relationship("Attachment")
