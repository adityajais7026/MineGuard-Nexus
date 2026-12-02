from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, ensure_demo_target_user, require_permissions
from app.core.database import get_db
from app.models import (
    Attachment,
    ComplianceEvidence,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    Department,
    Mine,
    User,
)
from app.schemas.operations import (
    ComplianceEvidenceCreate,
    ComplianceRecordCreate,
    ComplianceRecordOut,
    ComplianceRequirementCreate,
    ComplianceReviewRequest,
    LinkedCorrectiveActionOut,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users

router = APIRouter(prefix="/compliance", tags=["Compliance Management"])


def _batch_compliance_cas(db: Session, record_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[LinkedCorrectiveActionOut]]:
    ca_map: dict[uuid.UUID, list[LinkedCorrectiveActionOut]] = defaultdict(list)
    if not record_ids:
        return ca_map
    now = datetime.now(timezone.utc)
    cas = db.scalars(
        select(CorrectiveAction)
        .options(selectinload(CorrectiveAction.assignee))
        .where(CorrectiveAction.compliance_record_id.in_(record_ids))
        .order_by(CorrectiveAction.due_date.asc())
    ).all()
    for ca in cas:
        if ca.compliance_record_id is None:
            continue
        due = ca.due_date.replace(tzinfo=timezone.utc) if ca.due_date.tzinfo is None else ca.due_date
        ca_map[ca.compliance_record_id].append(
            LinkedCorrectiveActionOut(
                id=ca.id,
                action_code=ca.action_code,
                title=ca.title,
                priority=ca.priority,
                status=ca.status,
                assigned_to=ca.assigned_to,
                assignee_name=ca.assignee.full_name if ca.assignee else None,
                due_date=ca.due_date,
                is_overdue=ca.status not in {"verified", "closed"} and due < now,
            )
        )
    return ca_map


def _serialize_record(
    rec: ComplianceRecord,
    linked_cas: Optional[list[LinkedCorrectiveActionOut]] = None,
) -> ComplianceRecordOut:
    return ComplianceRecordOut(
        id=rec.id,
        requirement_id=rec.requirement_id,
        requirement_code=rec.requirement.code,
        requirement_title=rec.requirement.title,
        regulatory_category=rec.requirement.regulatory_category,
        authority_reference=rec.requirement.authority_reference,
        mine_id=rec.mine_id,
        mine_name=rec.mine.name if rec.mine else None,
        department_id=rec.department_id,
        department_name=rec.department.name if rec.department else None,
        responsible_officer_id=rec.responsible_officer_id,
        responsible_officer_name=rec.responsible_officer.full_name if rec.responsible_officer else None,
        status=rec.status,
        last_review_date=rec.last_review_date,
        next_review_date=rec.next_review_date,
        expiry_date=rec.expiry_date,
        remarks=rec.remarks,
        evidence_count=len(rec.evidence_items),
        is_demo=rec.is_demo,
        linked_corrective_actions=linked_cas if linked_cas is not None else [],
    )


@router.get("/requirements")
def list_requirements(
    ctx: CurrentUserContext = Depends(require_permissions("compliance:view")),
    db: Session = Depends(get_db),
):
    stmt = select(ComplianceRequirement)
    if ctx.is_demo_user and not ctx.is_super_admin:
        stmt = stmt.where(ComplianceRequirement.code.ilike("DEMO-%"))
    rows = db.scalars(stmt.order_by(ComplianceRequirement.code)).all()
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "title": r.title,
            "regulatory_category": r.regulatory_category,
            "authority_reference": r.authority_reference,
            "description": r.description,
            "frequency": r.frequency,
            "is_active": r.is_active,
        }
        for r in rows
    ]


@router.post("/requirements", status_code=status.HTTP_201_CREATED)
def create_requirement(
    payload: ComplianceRequirementCreate,
    ctx: CurrentUserContext = Depends(require_permissions("compliance:manage_requirements")),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if ctx.is_demo_user and not ctx.is_super_admin and not code.startswith("DEMO-"):
        code = f"DEMO-{code}"[:50]
    if db.scalar(select(ComplianceRequirement).where(ComplianceRequirement.code == code)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Requirement code already exists.")

    req = ComplianceRequirement(
        code=code,
        title=payload.title.strip(),
        regulatory_category=payload.regulatory_category.strip(),
        authority_reference=payload.authority_reference.strip(),
        description=payload.description.strip(),
        frequency=payload.frequency,
        created_by=ctx.user.id,
    )
    db.add(req)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="compliance_requirement_created",
        entity_type="compliance_requirement",
        entity_id=str(req.id),
        new_state={"code": req.code, "authority_reference": req.authority_reference},
    )
    db.commit()
    return {
        "id": str(req.id),
        "code": req.code,
        "title": req.title,
        "regulatory_category": req.regulatory_category,
        "authority_reference": req.authority_reference,
        "frequency": req.frequency,
    }


@router.get("/records")
def list_records(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("compliance:view")),
    db: Session = Depends(get_db),
):
    stmt = (
        select(ComplianceRecord)
        .join(ComplianceRecord.requirement)
        .options(
            selectinload(ComplianceRecord.requirement),
            selectinload(ComplianceRecord.mine),
            selectinload(ComplianceRecord.department),
            selectinload(ComplianceRecord.responsible_officer),
            selectinload(ComplianceRecord.evidence_items),
        )
    )
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view compliance records belonging to another mine.",
            )
        stmt = stmt.where(ComplianceRecord.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(ComplianceRecord.mine_id == mine_id)

    if status_filter:
        stmt = stmt.where(ComplianceRecord.status == status_filter)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ComplianceRequirement.code.ilike(like),
                ComplianceRequirement.title.ilike(like),
                ComplianceRequirement.authority_reference.ilike(like),
                ComplianceRequirement.regulatory_category.ilike(like),
            )
        )

    rows = db.scalars(stmt.order_by(ComplianceRecord.expiry_date.asc().nullslast())).all()
    ca_map = _batch_compliance_cas(db, [r.id for r in rows])
    return {
        "items": [_serialize_record(r, ca_map.get(r.id, [])) for r in rows],
        "total": len(rows),
    }


@router.post("/records", response_model=ComplianceRecordOut, status_code=status.HTTP_201_CREATED)
async def create_record(
    payload: ComplianceRecordCreate,
    ctx: CurrentUserContext = Depends(require_permissions("compliance:manage_requirements")),
    db: Session = Depends(get_db),
):
    req = db.get(ComplianceRequirement, payload.requirement_id)
    if req is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid requirement_id.")
    if ctx.is_demo_user and not ctx.is_super_admin and not req.code.upper().startswith("DEMO-"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration accounts can only reference DEMO-prefixed compliance requirements.",
        )
    mine_obj = db.get(Mine, payload.mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot create compliance records for another mine.")
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot write to operational mines.")

    if payload.department_id is not None:
        dept = db.get(Department, payload.department_id)
        if dept is None or dept.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )

    if payload.responsible_officer_id is not None:
        officer = db.get(User, payload.responsible_officer_id)
        if officer is None or officer.status != "active":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive responsible officer.")
        ensure_demo_target_user(ctx, officer)
        if officer.mine_id is not None and officer.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Responsible officer belongs to a different mine.",
            )

    rec = ComplianceRecord(
        requirement_id=payload.requirement_id,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        responsible_officer_id=payload.responsible_officer_id,
        status="pending_evidence",
        next_review_date=payload.next_review_date,
        expiry_date=payload.expiry_date,
        remarks=payload.remarks.strip() if payload.remarks else None,
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(rec)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="compliance_record_created",
        entity_type="compliance_record",
        entity_id=str(rec.id),
        new_state={"requirement_code": req.code, "mine_id": str(rec.mine_id), "status": rec.status},
    )
    if payload.responsible_officer_id:
        await notify_users(
            db,
            user_ids=[payload.responsible_officer_id],
            event_type="compliance_deadline",
            priority="medium",
            title=f"Compliance Requirement Assigned: {req.code}",
            message=f"You were assigned responsibility for '{req.title}'.",
            entity_type="compliance_record",
            entity_id=str(rec.id),
        )
    db.commit()

    loaded = db.scalar(
        select(ComplianceRecord)
        .options(
            selectinload(ComplianceRecord.requirement),
            selectinload(ComplianceRecord.mine),
            selectinload(ComplianceRecord.department),
            selectinload(ComplianceRecord.responsible_officer),
            selectinload(ComplianceRecord.evidence_items),
        )
        .where(ComplianceRecord.id == rec.id)
    )
    return _serialize_record(loaded, [])


@router.get("/records/{record_id}/evidence")
def list_record_evidence(
    record_id: uuid.UUID,
    ctx: CurrentUserContext = Depends(require_permissions("compliance:view")),
    db: Session = Depends(get_db),
):
    rec = db.get(ComplianceRecord, record_id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance record not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and rec.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Compliance record belongs to another mine.")
    items = db.scalars(
        select(ComplianceEvidence)
        .options(selectinload(ComplianceEvidence.submitter), selectinload(ComplianceEvidence.attachment))
        .where(ComplianceEvidence.compliance_record_id == record_id)
        .order_by(ComplianceEvidence.submitted_at.desc())
    ).all()
    return [
        {
            "id": str(ev.id),
            "title": ev.title,
            "notes": ev.notes,
            "submitted_by": ev.submitter.full_name if ev.submitter else None,
            "submitted_at": ev.submitted_at.isoformat(),
            "attachment_id": str(ev.attachment_id) if ev.attachment_id else None,
            "attachment_filename": ev.attachment.original_filename if ev.attachment else None,
            "attachment_size_bytes": ev.attachment.file_size_bytes if ev.attachment else None,
        }
        for ev in items
    ]


@router.post("/records/{record_id}/evidence", status_code=status.HTTP_201_CREATED)
async def submit_compliance_evidence(
    record_id: uuid.UUID,
    payload: ComplianceEvidenceCreate,
    ctx: CurrentUserContext = Depends(require_permissions("compliance:submit_evidence")),
    db: Session = Depends(get_db),
):
    rec = db.scalar(
        select(ComplianceRecord)
        .options(selectinload(ComplianceRecord.requirement))
        .where(ComplianceRecord.id == record_id)
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance record not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and rec.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot submit evidence for another mine.")
    if payload.attachment_id:
        att = db.get(Attachment, payload.attachment_id)
        if att is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Attachment not found.")
        if not ctx.is_super_admin and att.uploaded_by != ctx.user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach another user's upload.")
        if att.entity_type != "compliance" or (att.entity_id is not None and att.entity_id != str(rec.id)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attachment is linked to another record or is not a compliance upload.",
            )
        if att.entity_id is None:
            att.entity_id = str(rec.id)

    ev = ComplianceEvidence(
        compliance_record_id=rec.id,
        submitted_by=ctx.user.id,
        title=payload.title.strip(),
        notes=payload.notes.strip() if payload.notes else None,
        attachment_id=payload.attachment_id,
    )
    db.add(ev)
    if rec.status in {"pending_evidence", "non_compliant", "expired"}:
        rec.status = "under_review"

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="compliance_evidence_submitted",
        entity_type="compliance_record",
        entity_id=str(rec.id),
        new_state={"evidence_title": ev.title, "status": rec.status},
    )

    reviewers = find_users_by_roles_and_mine(db, ["compliance_officer", "mine_manager"], rec.mine_id)
    reviewers = [uid for uid in reviewers if uid != ctx.user.id]
    if reviewers:
        await notify_users(
            db,
            user_ids=reviewers,
            event_type="compliance_evidence_submitted",
            priority="medium",
            title=f"Compliance Evidence Submitted: {rec.requirement.code}",
            message=f"'{ev.title}' uploaded for review.",
            entity_type="compliance_record",
            entity_id=str(rec.id),
        )

    db.commit()
    return {"id": str(ev.id), "status": rec.status}


@router.post("/records/{record_id}/review", response_model=ComplianceRecordOut)
async def review_compliance_record(
    record_id: uuid.UUID,
    payload: ComplianceReviewRequest,
    ctx: CurrentUserContext = Depends(require_permissions("compliance:review")),
    db: Session = Depends(get_db),
):
    rec = db.scalar(
        select(ComplianceRecord)
        .options(
            selectinload(ComplianceRecord.requirement),
            selectinload(ComplianceRecord.mine),
            selectinload(ComplianceRecord.department),
            selectinload(ComplianceRecord.responsible_officer),
            selectinload(ComplianceRecord.evidence_items),
        )
        .where(ComplianceRecord.id == record_id)
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance record not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and rec.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot review compliance records for another mine.")

    assignee_id: Optional[uuid.UUID] = None
    if payload.status == "non_compliant" and payload.create_corrective_action:
        assignee_id = payload.action_assignee_id or rec.responsible_officer_id
        if assignee_id is not None:
            assignee = db.get(User, assignee_id)
            if assignee is None or assignee.status != "active":
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive corrective action assignee.")
            ensure_demo_target_user(ctx, assignee)
            if assignee.mine_id is not None and assignee.mine_id != rec.mine_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Corrective action assignee belongs to a different mine.",
                )

    prev_status = rec.status
    rec.status = payload.status
    rec.reviewed_by = ctx.user.id
    rec.last_review_date = date.today()
    if payload.next_review_date is not None:
        rec.next_review_date = payload.next_review_date
    if payload.expiry_date is not None:
        rec.expiry_date = payload.expiry_date
    if payload.remarks is not None:
        rec.remarks = payload.remarks.strip() or None

    created_ca_code: Optional[str] = None
    if payload.status == "non_compliant" and payload.create_corrective_action and assignee_id is not None:
        ca_code = f"CA-CMP-{uuid.uuid4().hex[:5].upper()}"
        ca = CorrectiveAction(
            action_code=ca_code,
            title=f"Remediate Non-Compliance: {rec.requirement.code}",
            description=rec.remarks or f"Address non-compliance for {rec.requirement.title}",
            source_type="compliance",
            compliance_record_id=rec.id,
            mine_id=rec.mine_id,
            department_id=rec.department_id,
            assigned_to=assignee_id,
            created_by=ctx.user.id,
            priority="high",
            status="assigned",
            due_date=datetime.now(timezone.utc) + timedelta(days=5),
            is_demo=rec.is_demo,
        )
        db.add(ca)
        created_ca_code = ca_code
        await notify_users(
            db,
            user_ids=[assignee_id],
            event_type="corrective_action_assigned",
            priority="high",
            title=f"Compliance Action Required: {ca_code}",
            message=f"{rec.requirement.code} marked Non-Compliant. Remediation assigned.",
            entity_type="compliance_record",
            entity_id=str(rec.id),
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="compliance_record_reviewed",
        entity_type="compliance_record",
        entity_id=str(rec.id),
        previous_state={"status": prev_status},
        new_state={"status": rec.status, "created_ca_code": created_ca_code},
    )
    db.commit()
    ca_map = _batch_compliance_cas(db, [rec.id])
    return _serialize_record(rec, ca_map.get(rec.id, []))
