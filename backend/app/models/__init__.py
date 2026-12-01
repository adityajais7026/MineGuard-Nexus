"""SQLAlchemy ORM models for MineGuard Nexus."""

from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.auth import Permission, RefreshToken, Role, RolePermission, User, UserRole
from app.models.org import Department, Mine, MineLocation, Worker
from app.models.incident import Incident, IncidentAssignment, IncidentHistory
from app.models.ai_detection import AIDetectionEvent
from app.models.environmental import AlertThreshold, EnvironmentalReading, EnvironmentalSensor
from app.models.compliance import ComplianceEvidence, ComplianceRecord, ComplianceRequirement
from app.models.inspection import Inspection, InspectionChecklist, InspectionFinding
from app.models.corrective_action import CorrectiveAction, CorrectiveActionEvidence
from app.models.system import Attachment, AuditLog, Notification, SystemSetting

__all__ = [
    "TimestampMixin",
    "UUIDPrimaryKeyMixin",
    "User",
    "Role",
    "Permission",
    "RolePermission",
    "UserRole",
    "RefreshToken",
    "Department",
    "Mine",
    "MineLocation",
    "Worker",
    "Incident",
    "IncidentAssignment",
    "IncidentHistory",
    "AIDetectionEvent",
    "EnvironmentalSensor",
    "EnvironmentalReading",
    "AlertThreshold",
    "ComplianceRequirement",
    "ComplianceRecord",
    "ComplianceEvidence",
    "Inspection",
    "InspectionChecklist",
    "InspectionFinding",
    "CorrectiveAction",
    "CorrectiveActionEvidence",
    "Notification",
    "AuditLog",
    "Attachment",
    "SystemSetting",
]
