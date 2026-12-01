from datetime import date, datetime
from typing import Any, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field


INCIDENT_CATEGORY_PATTERN = (
    "^(ppe_violation|unsafe_working_conditions|equipment_failure|equipment_hazard|"
    "fire_hazard|gas_exposure|roof_fall_risk|electrical_hazard|worker_injury|"
    "unauthorized_access|environmental_violation|worker_reported|other)$"
)


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=4, max_length=200)
    description: str = Field(..., min_length=8)
    category: str = Field(..., pattern=INCIDENT_CATEGORY_PATTERN)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    priority: str = Field(default="medium", pattern="^(low|medium|high|urgent)$")
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    ai_detection_event_id: Optional[uuid.UUID] = None
    attachment_ids: list[uuid.UUID] = Field(default_factory=list)


class IncidentUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=4, max_length=200)
    description: Optional[str] = Field(default=None, min_length=8)
    category: Optional[str] = Field(default=None, pattern=INCIDENT_CATEGORY_PATTERN)
    severity: Optional[str] = Field(default=None, pattern="^(low|medium|high|critical)$")
    priority: Optional[str] = Field(default=None, pattern="^(low|medium|high|urgent)$")
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    investigation_notes: Optional[str] = None
    resolution_summary: Optional[str] = None


class IncidentAssignRequest(BaseModel):
    assigned_to: uuid.UUID
    assignment_role: str = Field(default="supervisor", max_length=50)
    notes: Optional[str] = None


class IncidentStatusTransitionRequest(BaseModel):
    new_status: str = Field(
        ...,
        pattern="^(reported|under_review|assigned|investigation|action_required|pending_verification|resolved|closed)$",
    )
    notes: Optional[str] = None
    resolution_summary: Optional[str] = None


class IncidentHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    changed_by: uuid.UUID
    actor_name: Optional[str] = None
    previous_status: Optional[str] = None
    new_status: str
    action: str
    notes: Optional[str] = None
    created_at: datetime


class IncidentAttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    content_type: str
    file_size_bytes: int
    uploaded_by: uuid.UUID
    uploader_name: Optional[str] = None
    created_at: datetime


class LinkedCorrectiveActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action_code: str
    title: str
    priority: str
    status: str
    assigned_to: uuid.UUID
    assignee_name: Optional[str] = None
    due_date: datetime
    is_overdue: bool = False


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_number: str
    title: str
    description: str
    category: str
    severity: str
    priority: str
    status: str
    mine_id: uuid.UUID
    mine_name: Optional[str] = None
    department_id: Optional[uuid.UUID] = None
    department_name: Optional[str] = None
    location_id: Optional[uuid.UUID] = None
    location_name: Optional[str] = None
    reported_by: uuid.UUID
    reporter_name: Optional[str] = None
    assigned_to: Optional[uuid.UUID] = None
    assignee_name: Optional[str] = None
    verified_by: Optional[uuid.UUID] = None
    ai_detection_event_id: Optional[uuid.UUID] = None
    investigation_notes: Optional[str] = None
    resolution_summary: Optional[str] = None
    reported_at: datetime
    resolved_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    is_demo: bool
    history: list[IncidentHistoryOut] = []
    attachments: list[IncidentAttachmentOut] = []
    linked_corrective_actions: list[LinkedCorrectiveActionOut] = []


class CorrectiveActionCreate(BaseModel):
    title: str = Field(..., min_length=4, max_length=200)
    description: str = Field(..., min_length=5)
    source_type: str = Field(default="incident", pattern="^(incident|compliance|inspection|environmental|ai_detection)$")
    incident_id: Optional[uuid.UUID] = None
    compliance_record_id: Optional[uuid.UUID] = None
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    assigned_to: uuid.UUID
    priority: str = Field(default="medium", pattern="^(low|medium|high|urgent)$")
    due_date: datetime


class CorrectiveActionProgressRequest(BaseModel):
    status: str = Field(..., pattern="^(in_progress|evidence_submitted)$")
    notes: str = Field(..., min_length=3)
    attachment_id: Optional[uuid.UUID] = None


class CorrectiveActionVerifyRequest(BaseModel):
    approved: bool
    verification_notes: Optional[str] = None


class CorrectiveActionEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    submitted_by: uuid.UUID
    submitter_name: Optional[str] = None
    notes: str
    attachment_id: Optional[uuid.UUID] = None
    attachment_filename: Optional[str] = None
    submitted_at: datetime


class CorrectiveActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action_code: str
    title: str
    description: str
    source_type: str
    incident_id: Optional[uuid.UUID] = None
    incident_number: Optional[str] = None
    compliance_record_id: Optional[uuid.UUID] = None
    mine_id: uuid.UUID
    mine_name: Optional[str] = None
    department_id: Optional[uuid.UUID] = None
    department_name: Optional[str] = None
    assigned_to: uuid.UUID
    assignee_name: Optional[str] = None
    created_by: uuid.UUID
    creator_name: Optional[str] = None
    verified_by: Optional[uuid.UUID] = None
    verifier_name: Optional[str] = None
    priority: str
    status: str
    due_date: datetime
    completed_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None
    escalated_at: Optional[datetime] = None
    verification_notes: Optional[str] = None
    is_overdue: bool = False
    is_demo: bool
    evidence_items: list[CorrectiveActionEvidenceOut] = []


class ComplianceRequirementCreate(BaseModel):
    code: str = Field(..., min_length=3, max_length=50)
    title: str = Field(..., min_length=4, max_length=200)
    regulatory_category: str = Field(..., min_length=3, max_length=80)
    authority_reference: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=5)
    frequency: str = Field(default="quarterly", max_length=40)


class ComplianceRecordCreate(BaseModel):
    requirement_id: uuid.UUID
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    responsible_officer_id: Optional[uuid.UUID] = None
    next_review_date: Optional[date] = None
    expiry_date: Optional[date] = None
    remarks: Optional[str] = None


class ComplianceReviewRequest(BaseModel):
    status: str = Field(..., pattern="^(compliant|non_compliant|under_review|pending_evidence|expired)$")
    remarks: Optional[str] = None
    next_review_date: Optional[date] = None
    expiry_date: Optional[date] = None
    create_corrective_action: bool = False
    action_assignee_id: Optional[uuid.UUID] = None


class ComplianceEvidenceCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    notes: Optional[str] = None
    attachment_id: Optional[uuid.UUID] = None


class ComplianceRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    requirement_id: uuid.UUID
    requirement_code: str
    requirement_title: str
    regulatory_category: str
    authority_reference: str
    mine_id: uuid.UUID
    mine_name: Optional[str] = None
    department_id: Optional[uuid.UUID] = None
    department_name: Optional[str] = None
    responsible_officer_id: Optional[uuid.UUID] = None
    responsible_officer_name: Optional[str] = None
    status: str
    last_review_date: Optional[date] = None
    next_review_date: Optional[date] = None
    expiry_date: Optional[date] = None
    remarks: Optional[str] = None
    evidence_count: int = 0
    is_demo: bool
    linked_corrective_actions: list[LinkedCorrectiveActionOut] = []


class InspectionCreate(BaseModel):
    title: str = Field(..., min_length=4, max_length=200)
    category: str = Field(
        ...,
        pattern="^(workplace_safety|equipment_safety|ppe_compliance|environmental_inspection|operational_compliance)$",
    )
    mine_id: uuid.UUID
    department_id: Optional[uuid.UUID] = None
    location_id: Optional[uuid.UUID] = None
    inspector_id: uuid.UUID
    scheduled_at: datetime
    checklist_items: list[str] = []


class InspectionChecklistUpdate(BaseModel):
    status: str = Field(..., pattern="^(pending|pass|fail|na)$")
    remarks: Optional[str] = None


class InspectionFindingCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=5)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    is_violation: bool = True
    photo_attachment_id: Optional[uuid.UUID] = None
    create_corrective_action: bool = False
    action_assignee_id: Optional[uuid.UUID] = None


class InspectionCompleteRequest(BaseModel):
    overall_result: str = Field(..., pattern="^(satisfactory|minor_observations|violations_found|critical_halt)$")
    summary_notes: Optional[str] = None


ENVIRONMENTAL_PARAMETER_PATTERN = (
    "^(pm2_5|pm10|co|carbon_monoxide|co2|methane|oxygen|temperature|humidity|noise|water_quality|dust|air_quality)$"
)


class EnvironmentalSensorCreate(BaseModel):
    sensor_code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=120)
    parameter_type: str = Field(..., pattern=ENVIRONMENTAL_PARAMETER_PATTERN)
    unit: str = Field(..., min_length=1, max_length=20)
    mine_id: uuid.UUID
    location_id: Optional[uuid.UUID] = None
    data_source: str = Field(default="simulated", pattern="^(simulated|iot_mqtt|api_bridge|manual_field)$")
    status: str = Field(default="online", pattern="^(online|offline|maintenance)$")


class EnvironmentalSensorUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    location_id: Optional[uuid.UUID] = None
    data_source: Optional[str] = Field(default=None, pattern="^(simulated|iot_mqtt|api_bridge|manual_field)$")
    status: Optional[str] = Field(default=None, pattern="^(online|offline|maintenance)$")


class ThresholdCreate(BaseModel):
    parameter_type: str = Field(..., pattern=ENVIRONMENTAL_PARAMETER_PATTERN)
    mine_id: Optional[uuid.UUID] = None
    unit: str = Field(..., min_length=1, max_length=20)
    warning_min: Optional[float] = None
    warning_max: Optional[float] = None
    critical_min: Optional[float] = None
    critical_max: Optional[float] = None
    regulatory_reference: Optional[str] = Field(default=None, max_length=200)
    is_active: bool = True


class ThresholdUpdate(BaseModel):
    warning_min: Optional[float] = None
    warning_max: Optional[float] = None
    critical_min: Optional[float] = None
    critical_max: Optional[float] = None
    regulatory_reference: Optional[str] = Field(default=None, max_length=200)
    is_active: bool = True


class SensorReadingIngest(BaseModel):
    sensor_id: uuid.UUID
    value: float
    is_simulated: bool = False
    source_protocol: str = Field(default="api", max_length=30)
    notes: Optional[str] = None


class EnvironmentalAlertAcknowledgeRequest(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=1000)


class AIDetectionReviewRequest(BaseModel):
    review_status: str = Field(..., pattern="^(confirmed_violation|dismissed|verified_safe)$")
    review_notes: Optional[str] = None
    create_incident: bool = False
    incident_title: Optional[str] = Field(default=None, min_length=4, max_length=200)
    incident_category: Optional[str] = Field(default=None, pattern=INCIDENT_CATEGORY_PATTERN)
    incident_severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    assigned_to: Optional[uuid.UUID] = None


class PaginatedResponse(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int
