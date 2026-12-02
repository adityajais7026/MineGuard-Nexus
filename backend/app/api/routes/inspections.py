from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, ensure_demo_target_user, require_permissions
from app.core.database import get_db
from app.models import (
    Attachment,
    CorrectiveAction,
    Department,
    Inspection,
    InspectionChecklist,
    InspectionFinding,
    Mine,
    MineLocation,
    User,
)
from app.schemas.operations import (
    InspectionChecklistUpdate,
    InspectionCompleteRequest,
    InspectionCreate,
    InspectionFindingCreate,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users

router = APIRouter(prefix="/inspections", tags=["Inspections"])


def _load_finding_cas(db: Session, inspections: list[Inspection]) -> dict[uuid.UUID, CorrectiveAction]:
    ca_ids = [
        f.corrective_action_id
        for insp in inspections
        for f in insp.findings
        if f.corrective_action_id is not None
    ]
    if not ca_ids:
        return {}
    rows = db.scalars(
        select(CorrectiveAction)
        .options(selectinload(CorrectiveAction.assignee))
        .where(CorrectiveAction.id.in_(ca_ids))
    ).all()
    return {ca.id: ca for ca in rows}


def _serialize_inspection(insp: Inspection, ca_by_id: Optional[dict[uuid.UUID, CorrectiveAction]] = None) -> dict:
    ca_lookup = ca_by_id or {}
    return {
        "id": str(insp.id),
        "inspection_code": insp.inspection_code,
        "title": insp.title,
        "category": insp.category,
        "mine_id": str(insp.mine_id),
        "mine_name": insp.mine.name if insp.mine else None,
        "department_id": str(insp.department_id) if insp.department_id else None,
        "department_name": insp.department.name if insp.department else None,
        "location_id": str(insp.location_id) if insp.location_id else None,
        "location_name": insp.location.name if insp.location else None,
        "inspector_id": str(insp.inspector_id),
        "inspector_name": insp.inspector.full_name if insp.inspector else None,
        "scheduled_at": insp.scheduled_at.isoformat(),
        "completed_at": insp.completed_at.isoformat() if insp.completed_at else None,
        "status": insp.status,
        "overall_result": insp.overall_result,
        "summary_notes": insp.summary_notes,
        "is_demo": insp.is_demo,
        "checklists": [
            {
                "id": str(c.id),
                "item_text": c.item_text,
                "sort_order": c.sort_order,
                "status": c.status,
                "remarks": c.remarks,
            }
            for c in insp.checklists
        ],
        "findings": [
            {
                "id": str(f.id),
                "title": f.title,
                "description": f.description,
                "severity": f.severity,
                "is_violation": f.is_violation,
                "photo_attachment_id": str(f.photo_attachment_id) if f.photo_attachment_id else None,
                "photo_filename": f.attachment.original_filename if f.attachment else None,
                "corrective_action_id": str(f.corrective_action_id) if f.corrective_action_id else None,
                "corrective_action_code": (
                    ca_lookup[f.corrective_action_id].action_code
                    if f.corrective_action_id and f.corrective_action_id in ca_lookup
                    else None
                ),
                "corrective_action_status": (
                    ca_lookup[f.corrective_action_id].status
                    if f.corrective_action_id and f.corrective_action_id in ca_lookup
                    else None
                ),
                "corrective_action_assignee": (
                    ca_lookup[f.corrective_action_id].assignee.full_name
                    if f.corrective_action_id
                    and f.corrective_action_id in ca_lookup
                    and ca_lookup[f.corrective_action_id].assignee
                    else None
                ),
            }
            for f in insp.findings
        ],
    }


def _ensure_inspection_conduct_scope(ctx: CurrentUserContext, insp: Inspection) -> None:
    if ctx.is_super_admin:
        return
    if ctx.user.mine_id is not None and insp.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inspection belongs to another mine.")
    if "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1 and insp.inspector_id != ctx.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Site supervisors can only conduct inspections assigned to them.",
        )


def _load_inspection(db: Session, inspection_id: uuid.UUID) -> Inspection:
    insp = db.scalar(
        select(Inspection)
        .options(
            selectinload(Inspection.mine),
            selectinload(Inspection.department),
            selectinload(Inspection.location),
            selectinload(Inspection.inspector),
            selectinload(Inspection.checklists),
            selectinload(Inspection.findings).selectinload(InspectionFinding.attachment),
        )
        .where(Inspection.id == inspection_id)
    )
    if insp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inspection not found.")
    return insp


@router.get("")
def list_inspections(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("inspections:view")),
    db: Session = Depends(get_db),
):
    stmt = select(Inspection).options(
        selectinload(Inspection.mine),
        selectinload(Inspection.department),
        selectinload(Inspection.location),
        selectinload(Inspection.inspector),
        selectinload(Inspection.checklists),
        selectinload(Inspection.findings).selectinload(InspectionFinding.attachment),
    )
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view inspections belonging to another mine.",
            )
        stmt = stmt.where(Inspection.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(Inspection.mine_id == mine_id)

    if status_filter:
        stmt = stmt.where(Inspection.status == status_filter)
    if category:
        stmt = stmt.where(Inspection.category == category)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(Inspection.title.ilike(like), Inspection.inspection_code.ilike(like))
        )

    rows = db.scalars(stmt.order_by(Inspection.scheduled_at.desc())).all()
    ca_lookup = _load_finding_cas(db, rows)
    return {"items": [_serialize_inspection(r, ca_lookup) for r in rows], "total": len(rows)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def schedule_inspection(
    payload: InspectionCreate,
    ctx: CurrentUserContext = Depends(require_permissions("inspections:create")),
    db: Session = Depends(get_db),
):
    mine_obj = db.get(Mine, payload.mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot schedule inspections for another mine.")
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot write to operational mines.")

    if payload.department_id is not None:
        dept = db.get(Department, payload.department_id)
        if dept is None or dept.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )
    if payload.location_id is not None:
        loc = db.get(MineLocation, payload.location_id)
        if loc is None or loc.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location_id or location does not belong to the specified mine.",
            )

    inspector = db.get(User, payload.inspector_id)
    if inspector is None or inspector.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive inspector_id.")
    ensure_demo_target_user(ctx, inspector)
    if inspector.mine_id is not None and inspector.mine_id != payload.mine_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned inspector belongs to a different mine.",
        )

    code = f"INSP-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    insp = Inspection(
        inspection_code=code,
        title=payload.title.strip(),
        category=payload.category,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        location_id=payload.location_id,
        inspector_id=inspector.id,
        scheduled_at=payload.scheduled_at,
        status="scheduled",
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(insp)
    db.flush()

    cleaned_items = [text.strip() for text in payload.checklist_items if text.strip()]
    default_items = cleaned_items or [
        "Verify zone access controls and warning signage",
        "Check worker PPE compliance and equipment condition",
        "Inspect emergency egress and fire suppression readiness",
    ]
    for idx, text in enumerate(default_items, start=1):
        db.add(InspectionChecklist(inspection_id=insp.id, item_text=text, sort_order=idx))

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="inspection_scheduled",
        entity_type="inspection",
        entity_id=str(insp.id),
        new_state={"code": code, "inspector_id": str(inspector.id)},
    )
    await notify_users(
        db,
        user_ids=[inspector.id],
        event_type="upcoming_inspection",
        priority="medium",
        title=f"Inspection Scheduled: {code}",
        message=f"{insp.title} scheduled for {insp.scheduled_at.strftime('%d %b %Y %H:%M')}.",
        entity_type="inspection",
        entity_id=str(insp.id),
    )
    db.commit()
    loaded = _load_inspection(db, insp.id)
    return _serialize_inspection(loaded, _load_finding_cas(db, [loaded]))


@router.patch("/checklists/{item_id}")
def update_checklist_item(
    item_id: uuid.UUID,
    payload: InspectionChecklistUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("inspections:conduct")),
    db: Session = Depends(get_db),
):
    item = db.get(InspectionChecklist, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checklist item not found.")

    insp = db.get(Inspection, item.inspection_id)
    if insp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent inspection not found.")
    _ensure_inspection_conduct_scope(ctx, insp)
    if insp.status == "completed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Completed inspections cannot be modified.")

    item.status = payload.status
    if payload.remarks is not None:
        item.remarks = payload.remarks.strip() or None
    if insp.status == "scheduled":
        insp.status = "in_progress"
    db.commit()
    return {"id": str(item.id), "status": item.status, "remarks": item.remarks}


@router.post("/{inspection_id}/findings", status_code=status.HTTP_201_CREATED)
async def add_inspection_finding(
    inspection_id: uuid.UUID,
    payload: InspectionFindingCreate,
    ctx: CurrentUserContext = Depends(require_permissions("inspections:conduct")),
    db: Session = Depends(get_db),
):
    insp = _load_inspection(db, inspection_id)
    _ensure_inspection_conduct_scope(ctx, insp)
    if insp.status == "completed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot add findings to a completed inspection.")

    if payload.photo_attachment_id is not None:
        att = db.get(Attachment, payload.photo_attachment_id)
        if att is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Photo attachment not found.")
        if not ctx.is_super_admin and att.uploaded_by != ctx.user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach another user's upload.")
        if att.entity_type != "inspection" or (att.entity_id is not None and att.entity_id != str(insp.id)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attachment is linked to another record or is not an inspection upload.",
            )
        if att.entity_id is None:
            att.entity_id = str(insp.id)

    ca_id = None
    if payload.create_corrective_action:
        if not ctx.has_permission("corrective_actions:create") and not ctx.is_super_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Missing permission 'corrective_actions:create' to assign corrective actions from findings.",
            )
        if payload.action_assignee_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="action_assignee_id is required when create_corrective_action is enabled.",
            )
        assignee = db.get(User, payload.action_assignee_id)
        if assignee is None or assignee.status != "active":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive action assignee.")
        ensure_demo_target_user(ctx, assignee)
        if assignee.mine_id is not None and assignee.mine_id != insp.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Corrective action assignee belongs to a different mine.",
            )

        ca_code = f"CA-INSP-{uuid.uuid4().hex[:5].upper()}"
        ca = CorrectiveAction(
            action_code=ca_code,
            title=f"Inspection Finding: {payload.title.strip()}",
            description=payload.description.strip(),
            source_type="inspection",
            mine_id=insp.mine_id,
            department_id=insp.department_id,
            assigned_to=assignee.id,
            created_by=ctx.user.id,
            priority="urgent" if payload.severity == "critical" else ("high" if payload.severity == "high" else "medium"),
            status="assigned",
            due_date=datetime.now(timezone.utc) + timedelta(days=3),
            is_demo=insp.is_demo,
        )
        db.add(ca)
        db.flush()
        ca_id = ca.id
        await notify_users(
            db,
            user_ids=[assignee.id],
            event_type="corrective_action_assigned",
            priority="high",
            title=f"Inspection Corrective Action: {ca_code}",
            message=ca.title,
            entity_type="corrective_action",
            entity_id=str(ca.id),
        )

    finding = InspectionFinding(
        inspection_id=insp.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        severity=payload.severity,
        is_violation=payload.is_violation,
        photo_attachment_id=payload.photo_attachment_id,
        corrective_action_id=ca_id,
    )
    db.add(finding)
    if insp.status == "scheduled":
        insp.status = "in_progress"
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="inspection_finding_recorded",
        entity_type="inspection",
        entity_id=str(insp.id),
        new_state={
            "finding_title": finding.title,
            "severity": finding.severity,
            "is_violation": finding.is_violation,
            "corrective_action_id": str(ca_id) if ca_id else None,
        },
    )
    db.commit()
    loaded = _load_inspection(db, insp.id)
    return _serialize_inspection(loaded, _load_finding_cas(db, [loaded]))


@router.post("/{inspection_id}/complete")
async def complete_inspection(
    inspection_id: uuid.UUID,
    payload: InspectionCompleteRequest,
    ctx: CurrentUserContext = Depends(require_permissions("inspections:conduct")),
    db: Session = Depends(get_db),
):
    insp = _load_inspection(db, inspection_id)
    _ensure_inspection_conduct_scope(ctx, insp)
    if insp.status == "completed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Inspection is already completed.")

    insp.status = "completed"
    insp.overall_result = payload.overall_result
    insp.summary_notes = payload.summary_notes.strip() if payload.summary_notes else None
    insp.completed_at = datetime.now(timezone.utc)

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="inspection_completed",
        entity_type="inspection",
        entity_id=str(insp.id),
        new_state={"overall_result": insp.overall_result},
    )

    notify_roles = ["mine_manager", "compliance_officer"]
    if payload.overall_result in {"violations_found", "critical_halt"}:
        notify_roles.append("safety_officer")
    recipients = [uid for uid in find_users_by_roles_and_mine(db, notify_roles, insp.mine_id) if uid != ctx.user.id]
    if recipients:
        await notify_users(
            db,
            user_ids=recipients,
            event_type="inspection_completed",
            priority="critical" if payload.overall_result == "critical_halt" else "medium",
            title=f"Inspection Finalized: {insp.inspection_code}",
            message=f"{insp.title} completed with result '{payload.overall_result.replace('_', ' ')}'.",
            entity_type="inspection",
            entity_id=str(insp.id),
        )

    db.commit()
    loaded = _load_inspection(db, insp.id)
    return _serialize_inspection(loaded, _load_finding_cas(db, [loaded]))
