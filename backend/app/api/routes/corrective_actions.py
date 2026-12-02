from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, ensure_demo_target_user, require_permissions
from app.core.database import get_db
from app.models import (
    Attachment,
    ComplianceRecord,
    CorrectiveAction,
    CorrectiveActionEvidence,
    Department,
    Incident,
    IncidentHistory,
    Mine,
    User,
)
from app.schemas.operations import (
    CorrectiveActionCreate,
    CorrectiveActionEvidenceOut,
    CorrectiveActionOut,
    CorrectiveActionProgressRequest,
    CorrectiveActionVerifyRequest,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users

router = APIRouter(prefix="/corrective-actions", tags=["Corrective Actions"])


def _serialize_ca(ca: CorrectiveAction) -> CorrectiveActionOut:
    now = datetime.now(timezone.utc)
    due = ca.due_date.replace(tzinfo=timezone.utc) if ca.due_date.tzinfo is None else ca.due_date
    is_overdue = ca.status not in {"verified", "closed"} and due < now
    return CorrectiveActionOut(
        id=ca.id,
        action_code=ca.action_code,
        title=ca.title,
        description=ca.description,
        source_type=ca.source_type,
        incident_id=ca.incident_id,
        incident_number=ca.incident.incident_number if ca.incident else None,
        compliance_record_id=ca.compliance_record_id,
        mine_id=ca.mine_id,
        mine_name=ca.mine.name if ca.mine else None,
        department_id=ca.department_id,
        department_name=ca.department.name if ca.department else None,
        assigned_to=ca.assigned_to,
        assignee_name=ca.assignee.full_name if ca.assignee else None,
        created_by=ca.created_by,
        creator_name=ca.creator.full_name if ca.creator else None,
        verified_by=ca.verified_by,
        verifier_name=ca.verifier.full_name if ca.verifier else None,
        priority=ca.priority,
        status=ca.status,
        due_date=ca.due_date,
        completed_at=ca.completed_at,
        verified_at=ca.verified_at,
        escalated_at=ca.escalated_at,
        verification_notes=ca.verification_notes,
        is_overdue=is_overdue,
        is_demo=ca.is_demo,
        evidence_items=[
            CorrectiveActionEvidenceOut(
                id=ev.id,
                submitted_by=ev.submitted_by,
                submitter_name=ev.submitter.full_name if ev.submitter else None,
                notes=ev.notes,
                attachment_id=ev.attachment_id,
                attachment_filename=ev.attachment.original_filename if ev.attachment else None,
                submitted_at=ev.submitted_at,
            )
            for ev in ca.evidence_items
        ],
    )


def _load_ca(db: Session, ca_id: uuid.UUID) -> CorrectiveAction:
    ca = db.scalar(
        select(CorrectiveAction)
        .options(
            selectinload(CorrectiveAction.mine),
            selectinload(CorrectiveAction.department),
            selectinload(CorrectiveAction.incident),
            selectinload(CorrectiveAction.assignee),
            selectinload(CorrectiveAction.creator),
            selectinload(CorrectiveAction.verifier),
            selectinload(CorrectiveAction.evidence_items).selectinload(CorrectiveActionEvidence.submitter),
            selectinload(CorrectiveAction.evidence_items).selectinload(CorrectiveActionEvidence.attachment),
        )
        .where(CorrectiveAction.id == ca_id)
    )
    if ca is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Corrective action not found.")
    return ca


@router.get("")
def list_corrective_actions(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = Query(default=None),
    source_type: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    overdue_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: CurrentUserContext = Depends(require_permissions("corrective_actions:view")),
    db: Session = Depends(get_db),
):
    stmt = select(CorrectiveAction).options(
        selectinload(CorrectiveAction.mine),
        selectinload(CorrectiveAction.department),
        selectinload(CorrectiveAction.incident),
        selectinload(CorrectiveAction.assignee),
        selectinload(CorrectiveAction.creator),
        selectinload(CorrectiveAction.verifier),
        selectinload(CorrectiveAction.evidence_items).selectinload(CorrectiveActionEvidence.submitter),
        selectinload(CorrectiveAction.evidence_items).selectinload(CorrectiveActionEvidence.attachment),
    )

    if ctx.is_worker_only or ("site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1):
        if mine_id is not None and ctx.user.mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view corrective actions belonging to another mine.",
            )
        stmt = stmt.where(CorrectiveAction.assigned_to == ctx.user.id)
    elif not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view corrective actions belonging to another mine.",
            )
        stmt = stmt.where(CorrectiveAction.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(CorrectiveAction.mine_id == mine_id)

    if status_filter:
        stmt = stmt.where(CorrectiveAction.status == status_filter)
    if priority:
        stmt = stmt.where(CorrectiveAction.priority == priority)
    if source_type:
        stmt = stmt.where(CorrectiveAction.source_type == source_type)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                CorrectiveAction.action_code.ilike(like),
                CorrectiveAction.title.ilike(like),
                CorrectiveAction.description.ilike(like),
            )
        )

    rows = db.scalars(stmt.order_by(CorrectiveAction.due_date.asc())).all()
    serialized = [_serialize_ca(r) for r in rows]
    if overdue_only:
        serialized = [s for s in serialized if s.is_overdue]
    total = len(serialized)
    start = (page - 1) * page_size
    return {
        "items": serialized[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("", response_model=CorrectiveActionOut, status_code=status.HTTP_201_CREATED)
async def create_corrective_action(
    payload: CorrectiveActionCreate,
    ctx: CurrentUserContext = Depends(require_permissions("corrective_actions:create")),
    db: Session = Depends(get_db),
):
    mine_obj = db.get(Mine, payload.mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot assign actions to another mine.")
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot write to operational mines.")

    if payload.department_id is not None:
        dept = db.get(Department, payload.department_id)
        if dept is None or dept.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )

    assignee = db.get(User, payload.assigned_to)
    if assignee is None or assignee.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive assignee.")
    ensure_demo_target_user(ctx, assignee)
    if assignee.mine_id is not None and assignee.mine_id != payload.mine_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assignee belongs to a different mine than the corrective action.",
        )

    linked_inc: Optional[Incident] = None
    if payload.incident_id:
        linked_inc = db.get(Incident, payload.incident_id)
        if linked_inc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked incident not found.")
        if linked_inc.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linked incident belongs to a different mine.",
            )
        if linked_inc.status == "closed":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot create a corrective action for a closed incident.",
            )

    if payload.compliance_record_id:
        rec = db.get(ComplianceRecord, payload.compliance_record_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked compliance record not found.")
        if rec.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linked compliance record belongs to a different mine.",
            )

    code = f"CA-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    ca = CorrectiveAction(
        action_code=code,
        title=payload.title.strip(),
        description=payload.description.strip(),
        source_type=payload.source_type,
        incident_id=payload.incident_id,
        compliance_record_id=payload.compliance_record_id,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        assigned_to=assignee.id,
        created_by=ctx.user.id,
        priority=payload.priority,
        status="assigned",
        due_date=payload.due_date,
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(ca)
    db.flush()

    if linked_inc and linked_inc.status not in {"resolved", "closed"}:
        prev = linked_inc.status
        linked_inc.status = "action_required"
        db.add(
            IncidentHistory(
                incident_id=linked_inc.id,
                changed_by=ctx.user.id,
                previous_status=prev,
                new_status="action_required",
                action="corrective_action_created",
                notes=f"Created corrective action {code} assigned to {assignee.full_name}.",
            )
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="corrective_action_created",
        entity_type="corrective_action",
        entity_id=str(ca.id),
        new_state={"action_code": code, "assigned_to": str(assignee.id), "priority": ca.priority},
    )
    await notify_users(
        db,
        user_ids=[assignee.id],
        event_type="corrective_action_assigned",
        priority="high" if ca.priority in {"high", "urgent"} else "medium",
        title=f"Corrective Action Assigned: {code}",
        message=f"{ca.title} (Due: {ca.due_date.strftime('%d %b %Y')})",
        entity_type="corrective_action",
        entity_id=str(ca.id),
    )
    db.commit()
    return _serialize_ca(_load_ca(db, ca.id))


@router.post("/{action_id}/progress", response_model=CorrectiveActionOut)
async def submit_action_progress(
    action_id: uuid.UUID,
    payload: CorrectiveActionProgressRequest,
    ctx: CurrentUserContext = Depends(require_permissions("corrective_actions:submit_evidence")),
    db: Session = Depends(get_db),
):
    ca = _load_ca(db, action_id)
    if not ctx.is_super_admin and ctx.user.mine_id is not None and ca.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Corrective action belongs to another mine.")
    if (
        not ctx.is_super_admin
        and (ctx.is_worker_only or "site_supervisor" in ctx.role_codes)
        and ca.assigned_to != ctx.user.id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only update actions assigned to you.")
    if ca.status in {"verified", "closed"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action is already verified and closed.")

    if payload.attachment_id:
        att = db.get(Attachment, payload.attachment_id)
        if att is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Attachment not found.")
        if not ctx.is_super_admin and att.uploaded_by != ctx.user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach another user's upload.")
        if att.entity_type != "corrective_action" or (att.entity_id is not None and att.entity_id != str(ca.id)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attachment is linked to another record or is not a corrective action upload.",
            )
        if att.entity_id is None:
            att.entity_id = str(ca.id)

    prev_status = ca.status
    ca.status = payload.status
    if payload.status == "evidence_submitted":
        ca.completed_at = datetime.now(timezone.utc)

    db.add(
        CorrectiveActionEvidence(
            corrective_action_id=ca.id,
            submitted_by=ctx.user.id,
            notes=payload.notes.strip(),
            attachment_id=payload.attachment_id,
        )
    )
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="corrective_action_progress",
        entity_type="corrective_action",
        entity_id=str(ca.id),
        previous_state={"status": prev_status},
        new_state={"status": ca.status},
    )

    if ca.status == "evidence_submitted":
        if ca.incident_id:
            inc = db.get(Incident, ca.incident_id)
            if inc and inc.status == "action_required":
                inc.status = "pending_verification"
                db.add(
                    IncidentHistory(
                        incident_id=inc.id,
                        changed_by=ctx.user.id,
                        previous_status="action_required",
                        new_status="pending_verification",
                        action="evidence_submitted",
                        notes=f"Evidence submitted on {ca.action_code}.",
                    )
                )
        notify_targets = {ca.created_by}
        notify_roles = ["safety_officer", "mine_manager"]
        if ca.source_type in {"compliance", "inspection"}:
            notify_roles.append("compliance_officer")
        if ca.source_type == "environmental":
            notify_roles.append("environmental_officer")
        notify_targets.update(find_users_by_roles_and_mine(db, notify_roles, ca.mine_id))
        notify_targets.discard(ctx.user.id)
        if notify_targets:
            await notify_users(
                db,
                user_ids=list(notify_targets),
                event_type="corrective_action_evidence_submitted",
                priority="medium",
                title=f"Evidence Submitted: {ca.action_code}",
                message=f"{ctx.user.full_name} submitted completion evidence for independent verification.",
                entity_type="corrective_action",
                entity_id=str(ca.id),
            )

    db.commit()
    return _serialize_ca(_load_ca(db, ca.id))


@router.post("/{action_id}/verify", response_model=CorrectiveActionOut)
async def verify_corrective_action(
    action_id: uuid.UUID,
    payload: CorrectiveActionVerifyRequest,
    ctx: CurrentUserContext = Depends(require_permissions("corrective_actions:verify")),
    db: Session = Depends(get_db),
):
    ca = _load_ca(db, action_id)
    if not ctx.is_super_admin and ctx.user.mine_id is not None and ca.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Corrective action belongs to another mine.")

    # Separation of duties: executor / evidence submitter must NOT verify their own corrective action
    if ca.assigned_to == ctx.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties violation: the assigned executor cannot verify their own corrective action.",
        )
    if any(ev.submitted_by == ctx.user.id for ev in ca.evidence_items):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties violation: a user who submitted completion evidence cannot verify the same corrective action.",
        )

    if payload.approved:
        if ca.status != "evidence_submitted":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Corrective action can only be approved and closed after completion evidence is submitted.",
            )
    elif ca.status not in {"evidence_submitted", "in_progress"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot return corrective action while status is '{ca.status}'.",
        )

    prev_status = ca.status
    now = datetime.now(timezone.utc)
    if payload.approved:
        ca.status = "closed"
        ca.verified_by = ctx.user.id
        ca.verified_at = now
        ca.verification_notes = payload.verification_notes.strip() if payload.verification_notes else None
    else:
        ca.status = "in_progress"
        ca.verification_notes = (
            payload.verification_notes.strip()
            if payload.verification_notes
            else "Returned for additional remediation."
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="corrective_action_verified" if payload.approved else "corrective_action_rejected",
        entity_type="corrective_action",
        entity_id=str(ca.id),
        previous_state={"status": prev_status},
        new_state={"status": ca.status, "verified_by": str(ctx.user.id) if payload.approved else None},
    )
    await notify_users(
        db,
        user_ids=[ca.assigned_to],
        event_type="corrective_action_verification",
        priority="medium",
        title=f"Action {'Verified & Closed' if payload.approved else 'Returned'}: {ca.action_code}",
        message=ca.verification_notes or "Verification status updated.",
        entity_type="corrective_action",
        entity_id=str(ca.id),
    )
    db.commit()
    return _serialize_ca(_load_ca(db, ca.id))


@router.post("/escalate-overdue")
async def escalate_overdue_actions(
    ctx: CurrentUserContext = Depends(require_permissions("corrective_actions:verify")),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    stmt = select(CorrectiveAction).where(CorrectiveAction.status.in_(["assigned", "in_progress"]))
    if not ctx.is_super_admin and ctx.user.mine_id:
        stmt = stmt.where(CorrectiveAction.mine_id == ctx.user.mine_id)

    escalated_codes: list[str] = []
    for ca in db.scalars(stmt).all():
        due = ca.due_date.replace(tzinfo=timezone.utc) if ca.due_date.tzinfo is None else ca.due_date
        if due < now and ca.escalated_at is None:
            ca.escalated_at = now
            escalated_codes.append(ca.action_code)
            managers = find_users_by_roles_and_mine(db, ["mine_manager", "safety_officer"], ca.mine_id)
            targets = list(set(managers + [ca.assigned_to]))
            await notify_users(
                db,
                user_ids=targets,
                event_type="overdue_corrective_action",
                priority="critical",
                title=f"OVERDUE Action Escalated: {ca.action_code}",
                message=f"'{ca.title}' exceeded its deadline ({due.strftime('%d %b %Y')}).",
                entity_type="corrective_action",
                entity_id=str(ca.id),
            )
            record_audit_log(
                db,
                user_id=ctx.user.id,
                action="corrective_action_overdue_escalated",
                entity_type="corrective_action",
                entity_id=str(ca.id),
                new_state={"action_code": ca.action_code, "escalated_at": now.isoformat()},
            )
    db.commit()
    return {"escalated_count": len(escalated_codes), "action_codes": escalated_codes}
