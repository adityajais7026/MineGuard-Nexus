from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, ensure_demo_target_user, require_permissions
from app.core.database import get_db
from app.models import (
    AIDetectionEvent,
    Attachment,
    CorrectiveAction,
    Department,
    Incident,
    IncidentAssignment,
    IncidentHistory,
    Mine,
    MineLocation,
    User,
)
from app.schemas.operations import (
    IncidentAssignRequest,
    IncidentAttachmentOut,
    IncidentCreate,
    IncidentHistoryOut,
    IncidentOut,
    IncidentStatusTransitionRequest,
    IncidentUpdate,
    LinkedCorrectiveActionOut,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users

router = APIRouter(prefix="/incidents", tags=["Incidents"])

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "reported": {"under_review", "assigned", "investigation", "action_required"},
    "under_review": {"assigned", "investigation", "action_required", "resolved"},
    "assigned": {"investigation", "action_required", "pending_verification"},
    "investigation": {"assigned", "action_required", "pending_verification", "resolved"},
    "action_required": {"pending_verification", "investigation"},
    "pending_verification": {"resolved", "action_required", "closed"},
    "resolved": {"closed", "action_required"},
    "closed": set(),
}


def _batch_incident_extras(
    db: Session,
    incident_ids: list[uuid.UUID],
) -> tuple[dict[uuid.UUID, list[IncidentAttachmentOut]], dict[uuid.UUID, list[LinkedCorrectiveActionOut]]]:
    att_map: dict[uuid.UUID, list[IncidentAttachmentOut]] = defaultdict(list)
    ca_map: dict[uuid.UUID, list[LinkedCorrectiveActionOut]] = defaultdict(list)
    if not incident_ids:
        return att_map, ca_map

    str_ids = [str(i) for i in incident_ids]
    atts = db.scalars(
        select(Attachment)
        .options(selectinload(Attachment.uploader))
        .where(Attachment.entity_type == "incident", Attachment.entity_id.in_(str_ids))
        .order_by(Attachment.created_at.desc())
    ).all()
    for att in atts:
        if not att.entity_id:
            continue
        try:
            inc_uuid = uuid.UUID(att.entity_id)
        except ValueError:
            continue
        att_map[inc_uuid].append(
            IncidentAttachmentOut(
                id=att.id,
                original_filename=att.original_filename,
                content_type=att.content_type,
                file_size_bytes=att.file_size_bytes,
                uploaded_by=att.uploaded_by,
                uploader_name=att.uploader.full_name if att.uploader else None,
                created_at=att.created_at,
            )
        )

    now = datetime.now(timezone.utc)
    cas = db.scalars(
        select(CorrectiveAction)
        .options(selectinload(CorrectiveAction.assignee))
        .where(CorrectiveAction.incident_id.in_(incident_ids))
        .order_by(CorrectiveAction.due_date.asc())
    ).all()
    for ca in cas:
        if ca.incident_id is None:
            continue
        due = ca.due_date.replace(tzinfo=timezone.utc) if ca.due_date.tzinfo is None else ca.due_date
        is_overdue = ca.status not in {"verified", "closed"} and due < now
        ca_map[ca.incident_id].append(
            LinkedCorrectiveActionOut(
                id=ca.id,
                action_code=ca.action_code,
                title=ca.title,
                priority=ca.priority,
                status=ca.status,
                assigned_to=ca.assigned_to,
                assignee_name=ca.assignee.full_name if ca.assignee else None,
                due_date=ca.due_date,
                is_overdue=is_overdue,
            )
        )

    return att_map, ca_map


def _serialize_incident(
    inc: Incident,
    *,
    attachments: Optional[list[IncidentAttachmentOut]] = None,
    linked_cas: Optional[list[LinkedCorrectiveActionOut]] = None,
) -> IncidentOut:
    return IncidentOut(
        id=inc.id,
        incident_number=inc.incident_number,
        title=inc.title,
        description=inc.description,
        category=inc.category,
        severity=inc.severity,
        priority=inc.priority,
        status=inc.status,
        mine_id=inc.mine_id,
        mine_name=inc.mine.name if inc.mine else None,
        department_id=inc.department_id,
        department_name=inc.department.name if inc.department else None,
        location_id=inc.location_id,
        location_name=inc.location.name if inc.location else None,
        reported_by=inc.reported_by,
        reporter_name=inc.reporter.full_name if inc.reporter else None,
        assigned_to=inc.assigned_to,
        assignee_name=inc.assignee.full_name if inc.assignee else None,
        verified_by=inc.verified_by,
        ai_detection_event_id=inc.ai_detection_event_id,
        investigation_notes=inc.investigation_notes,
        resolution_summary=inc.resolution_summary,
        reported_at=inc.reported_at,
        resolved_at=inc.resolved_at,
        closed_at=inc.closed_at,
        is_demo=inc.is_demo,
        history=[
            IncidentHistoryOut(
                id=h.id,
                changed_by=h.changed_by,
                actor_name=h.actor.full_name if h.actor else None,
                previous_status=h.previous_status,
                new_status=h.new_status,
                action=h.action,
                notes=h.notes,
                created_at=h.created_at,
            )
            for h in inc.history
        ],
        attachments=attachments if attachments is not None else [],
        linked_corrective_actions=linked_cas if linked_cas is not None else [],
    )


def _serialize_single_incident(db: Session, inc: Incident) -> IncidentOut:
    att_map, ca_map = _batch_incident_extras(db, [inc.id])
    return _serialize_incident(
        inc,
        attachments=att_map.get(inc.id, []),
        linked_cas=ca_map.get(inc.id, []),
    )


def _ensure_incident_access(ctx: CurrentUserContext, inc: Incident) -> None:
    if ctx.is_super_admin:
        return
    if ctx.is_worker_only:
        if inc.reported_by != ctx.user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this incident.")
        return
    if "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1:
        if (
            inc.assigned_to != ctx.user.id
            and inc.reported_by != ctx.user.id
            and (ctx.user.mine_id is None or inc.mine_id != ctx.user.mine_id)
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incident outside your assigned scope.")
        return
    if ctx.user.mine_id is not None and inc.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incident belongs to another mine.")


def _load_incident(db: Session, incident_id: uuid.UUID) -> Incident:
    inc = db.scalar(
        select(Incident)
        .options(
            selectinload(Incident.mine),
            selectinload(Incident.department),
            selectinload(Incident.location),
            selectinload(Incident.reporter),
            selectinload(Incident.assignee),
            selectinload(Incident.history).selectinload(IncidentHistory.actor),
        )
        .where(Incident.id == incident_id)
    )
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    return inc


@router.get("")
def list_incidents(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: CurrentUserContext = Depends(require_permissions("incidents:view")),
    db: Session = Depends(get_db),
):
    stmt = select(Incident).options(
        selectinload(Incident.mine),
        selectinload(Incident.department),
        selectinload(Incident.location),
        selectinload(Incident.reporter),
        selectinload(Incident.assignee),
        selectinload(Incident.history).selectinload(IncidentHistory.actor),
    )

    if ctx.is_worker_only:
        if mine_id is not None and ctx.user.mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view incidents of another mine.")
        stmt = stmt.where(Incident.reported_by == ctx.user.id)
    elif "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1:
        if mine_id is not None and ctx.user.mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view incidents of another mine.")
        if ctx.user.mine_id:
            stmt = stmt.where(
                or_(Incident.assigned_to == ctx.user.id, Incident.reported_by == ctx.user.id, Incident.mine_id == ctx.user.mine_id)
            )
        else:
            stmt = stmt.where(or_(Incident.assigned_to == ctx.user.id, Incident.reported_by == ctx.user.id))
    elif not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view incidents of another mine.")
        stmt = stmt.where(Incident.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(Incident.mine_id == mine_id)

    if status_filter:
        stmt = stmt.where(Incident.status == status_filter)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    if category:
        stmt = stmt.where(Incident.category == category)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Incident.title.ilike(like),
                Incident.incident_number.ilike(like),
                Incident.description.ilike(like),
            )
        )

    rows = db.scalars(stmt.order_by(Incident.reported_at.desc())).all()
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]
    att_map, ca_map = _batch_incident_extras(db, [r.id for r in page_rows])
    items = [
        _serialize_incident(r, attachments=att_map.get(r.id, []), linked_cas=ca_map.get(r.id, []))
        for r in page_rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def create_incident(
    payload: IncidentCreate,
    ctx: CurrentUserContext = Depends(require_permissions("incidents:create")),
    db: Session = Depends(get_db),
):
    mine_obj = db.get(Mine, payload.mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot report incidents for another mine.")
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot write to operational mines.")

    target_dept_id = payload.department_id
    if target_dept_id is None and ctx.user.mine_id == payload.mine_id:
        target_dept_id = ctx.user.department_id
    if target_dept_id is not None:
        dept = db.get(Department, target_dept_id)
        if dept is None or dept.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )

    target_loc_id = payload.location_id
    if target_loc_id is None and ctx.user.mine_id == payload.mine_id:
        target_loc_id = ctx.user.assigned_location_id
    if target_loc_id is not None:
        loc = db.get(MineLocation, target_loc_id)
        if loc is None or loc.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location_id or location does not belong to the specified mine.",
            )

    if payload.ai_detection_event_id is not None:
        ai_ev = db.get(AIDetectionEvent, payload.ai_detection_event_id)
        if ai_ev is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid ai_detection_event_id.",
            )
        if ai_ev.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="AI detection event belongs to a different mine.",
            )
        if ctx.is_demo_user and not ctx.is_super_admin and not ai_ev.is_demo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Demonstration accounts can only reference demonstration AI detection events.",
            )

    staged_attachments: list[Attachment] = []
    if payload.attachment_ids:
        for att_id in dict.fromkeys(payload.attachment_ids):
            att = db.get(Attachment, att_id)
            if att is None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more attachment_ids do not exist.")
            if att.uploaded_by != ctx.user.id and not ctx.is_super_admin:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach another user's upload.")
            if att.entity_type != "incident" or att.entity_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Attachment is already linked or is not an incident upload.",
                )
            staged_attachments.append(att)

    inc_num = f"INC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    inc = Incident(
        incident_number=inc_num,
        title=payload.title.strip(),
        description=payload.description.strip(),
        category=payload.category,
        severity=payload.severity,
        priority=payload.priority,
        status="reported",
        mine_id=payload.mine_id,
        department_id=target_dept_id,
        location_id=target_loc_id,
        reported_by=ctx.user.id,
        ai_detection_event_id=payload.ai_detection_event_id,
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(inc)
    db.flush()

    for att in staged_attachments:
        att.entity_id = str(inc.id)

    db.add(
        IncidentHistory(
            incident_id=inc.id,
            changed_by=ctx.user.id,
            previous_status=None,
            new_status="reported",
            action="incident_reported",
            notes=(
                f"Incident reported through MineGuard Nexus with {len(staged_attachments)} attachment(s)."
                if staged_attachments
                else "Incident reported through MineGuard Nexus."
            ),
        )
    )
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="incident_created",
        entity_type="incident",
        entity_id=str(inc.id),
        new_state={
            "incident_number": inc_num,
            "category": inc.category,
            "severity": inc.severity,
            "attachments": len(staged_attachments),
        },
    )

    notify_roles = ["safety_officer", "mine_manager", "site_supervisor"]
    if inc.category in {"environmental_violation", "gas_exposure"}:
        notify_roles.append("environmental_officer")
    recipients = [uid for uid in find_users_by_roles_and_mine(db, notify_roles, inc.mine_id) if uid != ctx.user.id]
    if recipients:
        await notify_users(
            db,
            user_ids=recipients,
            event_type="new_safety_incident",
            priority="critical" if inc.severity == "critical" else "high",
            title=f"New Incident Reported: {inc_num}",
            message=f"{inc.title} (Severity: {inc.severity.upper()})",
            entity_type="incident",
            entity_id=str(inc.id),
        )

    db.commit()
    return _serialize_single_incident(db, _load_incident(db, inc.id))


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(
    incident_id: uuid.UUID,
    ctx: CurrentUserContext = Depends(require_permissions("incidents:view")),
    db: Session = Depends(get_db),
):
    inc = _load_incident(db, incident_id)
    _ensure_incident_access(ctx, inc)
    return _serialize_single_incident(db, inc)


@router.patch("/{incident_id}", response_model=IncidentOut)
def update_incident(
    incident_id: uuid.UUID,
    payload: IncidentUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("incidents:view")),
    db: Session = Depends(get_db),
):
    if not (
        ctx.is_super_admin
        or ctx.has_permission("incidents:edit")
        or ctx.has_permission("incidents:investigate")
        or ctx.has_permission("incidents:verify")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to edit or investigate incidents.",
        )

    inc = _load_incident(db, incident_id)
    _ensure_incident_access(ctx, inc)

    if inc.status == "closed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Closed incidents are archived and cannot be edited.",
        )

    fields = payload.model_fields_set
    edit_only_fields = {"title", "description", "category", "severity", "priority", "department_id", "location_id"}
    if fields.intersection(edit_only_fields) and not (ctx.is_super_admin or ctx.has_permission("incidents:edit")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing permission 'incidents:edit' to modify incident core details.",
        )

    if "investigation_notes" in fields and not (ctx.is_super_admin or ctx.has_permission("incidents:investigate")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized investigators can record investigation notes.",
        )

    if "resolution_summary" in fields and not (
        ctx.is_super_admin
        or ctx.has_permission("incidents:investigate")
        or ctx.has_permission("incidents:verify")
        or ctx.has_permission("incidents:edit")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update resolution summary.",
        )

    prev = {
        "category": inc.category,
        "severity": inc.severity,
        "priority": inc.priority,
        "status": inc.status,
    }
    changed_labels: list[str] = []

    if payload.title is not None:
        inc.title = payload.title.strip()
        changed_labels.append("title")
    if payload.description is not None:
        inc.description = payload.description.strip()
        changed_labels.append("description")
    if payload.category is not None:
        inc.category = payload.category
        changed_labels.append(f"category={payload.category}")
    if payload.severity is not None:
        inc.severity = payload.severity
        changed_labels.append(f"severity={payload.severity}")
    if payload.priority is not None:
        inc.priority = payload.priority
        changed_labels.append(f"priority={payload.priority}")
    if "department_id" in fields:
        if payload.department_id is not None:
            dept = db.get(Department, payload.department_id)
            if dept is None or dept.mine_id != inc.mine_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid department_id or department does not belong to this mine.",
                )
        inc.department_id = payload.department_id
        changed_labels.append("department")
    if "location_id" in fields:
        if payload.location_id is not None:
            loc = db.get(MineLocation, payload.location_id)
            if loc is None or loc.mine_id != inc.mine_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid location_id or location does not belong to this mine.",
                )
        inc.location_id = payload.location_id
        changed_labels.append("location")
    if "investigation_notes" in fields:
        inc.investigation_notes = payload.investigation_notes.strip() if payload.investigation_notes else None
        changed_labels.append("investigation notes")
    if "resolution_summary" in fields:
        inc.resolution_summary = payload.resolution_summary.strip() if payload.resolution_summary else None
        changed_labels.append("resolution summary")

    detail_summary = ", ".join(changed_labels) if changed_labels else "incident record"
    db.add(
        IncidentHistory(
            incident_id=inc.id,
            changed_by=ctx.user.id,
            previous_status=inc.status,
            new_status=inc.status,
            action="incident_updated",
            notes=f"Updated {detail_summary}.",
        )
    )
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="incident_updated",
        entity_type="incident",
        entity_id=str(inc.id),
        previous_state=prev,
        new_state={
            "category": inc.category,
            "severity": inc.severity,
            "priority": inc.priority,
            "status": inc.status,
        },
    )
    db.commit()
    return _serialize_single_incident(db, _load_incident(db, inc.id))


@router.post("/{incident_id}/assign", response_model=IncidentOut)
async def assign_incident(
    incident_id: uuid.UUID,
    payload: IncidentAssignRequest,
    ctx: CurrentUserContext = Depends(require_permissions("incidents:assign")),
    db: Session = Depends(get_db),
):
    inc = _load_incident(db, incident_id)
    _ensure_incident_access(ctx, inc)

    if inc.status == "closed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot reassign a closed incident.")

    assignee = db.get(User, payload.assigned_to)
    if assignee is None or assignee.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive assignee.")
    ensure_demo_target_user(ctx, assignee)
    if assignee.mine_id is not None and assignee.mine_id != inc.mine_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assignee belongs to a different mine than the incident.",
        )

    prev_status = inc.status
    inc.assigned_to = assignee.id
    if inc.status in {"reported", "under_review"}:
        inc.status = "assigned"

    db.add(
        IncidentAssignment(
            incident_id=inc.id,
            assigned_to=assignee.id,
            assigned_by=ctx.user.id,
            assignment_role=payload.assignment_role,
            notes=payload.notes,
            is_active=True,
        )
    )
    db.add(
        IncidentHistory(
            incident_id=inc.id,
            changed_by=ctx.user.id,
            previous_status=prev_status,
            new_status=inc.status,
            action="incident_assigned",
            notes=payload.notes or f"Assigned to {assignee.full_name}.",
        )
    )
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="incident_assigned",
        entity_type="incident",
        entity_id=str(inc.id),
        previous_state={"status": prev_status},
        new_state={"status": inc.status, "assigned_to": str(assignee.id)},
    )
    await notify_users(
        db,
        user_ids=[assignee.id],
        event_type="incident_assigned",
        priority="high",
        title=f"Incident Assigned: {inc.incident_number}",
        message=f"You have been assigned to '{inc.title}'.",
        entity_type="incident",
        entity_id=str(inc.id),
    )
    if inc.reported_by not in {ctx.user.id, assignee.id}:
        await notify_users(
            db,
            user_ids=[inc.reported_by],
            event_type="incident_updated",
            priority="medium",
            title=f"Report Assigned: {inc.incident_number}",
            message=f"Your reported hazard '{inc.title}' has been assigned to {assignee.full_name}.",
            entity_type="incident",
            entity_id=str(inc.id),
        )
    db.commit()
    return _serialize_single_incident(db, _load_incident(db, inc.id))


@router.post("/{incident_id}/transition", response_model=IncidentOut)
async def transition_incident_status(
    incident_id: uuid.UUID,
    payload: IncidentStatusTransitionRequest,
    ctx: CurrentUserContext = Depends(require_permissions("incidents:view")),
    db: Session = Depends(get_db),
):
    inc = _load_incident(db, incident_id)
    _ensure_incident_access(ctx, inc)

    if inc.status == "closed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Closed incidents cannot be transitioned.")

    new_status = payload.new_status
    if new_status == inc.status:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incident is already in this status.")

    if new_status not in ALLOWED_TRANSITIONS.get(inc.status, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status transition from '{inc.status}' to '{new_status}'.",
        )

    if new_status == "assigned" and not ctx.has_permission("incidents:assign"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing permission 'incidents:assign' to mark incident as 'assigned'.",
        )

    if new_status == "under_review" and not (
        ctx.has_permission("incidents:investigate")
        or ctx.has_permission("incidents:assign")
        or ctx.has_permission("incidents:edit")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to begin incident review.")

    if new_status in {"investigation", "action_required"} and not (
        ctx.has_permission("incidents:investigate") or ctx.has_permission("incidents:assign")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to advance investigation.")

    if new_status == "pending_verification" and not (
        ctx.has_permission("incidents:edit") or ctx.has_permission("corrective_actions:submit_evidence")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to submit for verification.")

    if new_status in {"resolved", "closed"}:
        req_perm = "incidents:close" if new_status == "closed" else "incidents:verify"
        if not ctx.has_permission(req_perm):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing permission '{req_perm}' to mark incident as '{new_status}'.",
            )

    prev_status = inc.status
    inc.status = new_status
    now = datetime.now(timezone.utc)
    if new_status == "resolved":
        inc.resolved_at = now
        inc.verified_by = ctx.user.id
    if new_status == "closed":
        inc.closed_at = now
        if inc.verified_by is None:
            inc.verified_by = ctx.user.id
    if payload.resolution_summary:
        inc.resolution_summary = payload.resolution_summary.strip()

    db.add(
        IncidentHistory(
            incident_id=inc.id,
            changed_by=ctx.user.id,
            previous_status=prev_status,
            new_status=new_status,
            action=f"status_changed_to_{new_status}",
            notes=payload.notes,
        )
    )
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="incident_status_transition",
        entity_type="incident",
        entity_id=str(inc.id),
        previous_state={"status": prev_status},
        new_state={"status": new_status},
    )

    if new_status in {"resolved", "closed"}:
        targets = [inc.reported_by]
        if inc.assigned_to:
            targets.append(inc.assigned_to)
        await notify_users(
            db,
            user_ids=targets,
            event_type="incident_resolution",
            priority="medium",
            title=f"Incident {new_status.title()}: {inc.incident_number}",
            message=payload.notes or f"Incident '{inc.title}' marked {new_status}.",
            entity_type="incident",
            entity_id=str(inc.id),
        )
    else:
        status_label = new_status.replace("_", " ").title()
        update_targets = {inc.reported_by}
        if inc.assigned_to:
            update_targets.add(inc.assigned_to)
        if new_status == "under_review" and inc.severity in {"high", "critical"}:
            update_targets.update(find_users_by_roles_and_mine(db, ["safety_officer"], inc.mine_id))
        update_targets.discard(ctx.user.id)
        if update_targets:
            await notify_users(
                db,
                user_ids=list(update_targets),
                event_type="incident_updated",
                priority="high" if inc.severity in {"high", "critical"} else "medium",
                title=f"Incident Update ({status_label}): {inc.incident_number}",
                message=payload.notes or f"'{inc.title}' moved to {status_label}.",
                entity_type="incident",
                entity_id=str(inc.id),
            )

    db.commit()
    return _serialize_single_incident(db, _load_incident(db, inc.id))
