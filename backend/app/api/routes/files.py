from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserContext, get_current_user_ctx, require_permissions
from app.core.database import get_db
from app.models import (
    AIDetectionEvent,
    Attachment,
    ComplianceRecord,
    CorrectiveAction,
    Incident,
    IncidentHistory,
    Inspection,
)
from app.services.audit_service import record_audit_log
from app.services.storage_service import ALL_ALLOWED_CONTENT_TYPES, storage_service

router = APIRouter(prefix="/files", tags=["Attachments & Media"])

ENTITY_VIEW_PERMISSIONS: dict[str, str] = {
    "incident": "incidents:view",
    "corrective_action": "corrective_actions:view",
    "compliance": "compliance:view",
    "inspection": "inspections:view",
    "ai_detection": "ai_monitoring:view",
}


ENTITY_UPLOAD_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "incident": (
        "incidents:create",
        "incidents:edit",
        "incidents:investigate",
        "incidents:verify",
        "corrective_actions:submit_evidence",
    ),
    "corrective_action": (
        "corrective_actions:submit_evidence",
        "corrective_actions:create",
        "corrective_actions:verify",
    ),
    "compliance": (
        "compliance:submit_evidence",
        "compliance:review",
        "compliance:manage_requirements",
    ),
    "inspection": (
        "inspections:conduct",
        "inspections:create",
    ),
    "ai_detection": (
        "ai_monitoring:upload",
        "ai_monitoring:review",
    ),
}


def _ensure_attachment_access(db: Session, ctx: CurrentUserContext, att: Attachment) -> None:
    if ctx.is_super_admin or att.uploaded_by == ctx.user.id:
        return

    req_perm = ENTITY_VIEW_PERMISSIONS.get(att.entity_type)
    if req_perm is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this attachment.",
        )
    if not ctx.has_permission(req_perm):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Insufficient permissions. Missing: {req_perm}",
        )

    # Fail closed on staged/unlinked, malformed, or dangling entity references
    if not att.entity_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staged or unlinked attachments are restricted to their uploader.",
        )
    try:
        eid = uuid.UUID(att.entity_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Attachment reference is invalid.",
        )

    target_mine_id: uuid.UUID | None = None
    target_is_demo = False
    if att.entity_type == "incident":
        inc = db.get(Incident, eid)
        if inc is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Attachment parent record not found.")
        if ctx.is_worker_only and inc.reported_by != ctx.user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this attachment.")
        target_mine_id = inc.mine_id
        target_is_demo = bool(inc.is_demo)
    elif att.entity_type == "corrective_action":
        ca = db.get(CorrectiveAction, eid)
        if ca is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Attachment parent record not found.")
        if (
            (ctx.is_worker_only or ("site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1))
            and ca.assigned_to != ctx.user.id
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this attachment.")
        target_mine_id = ca.mine_id
        target_is_demo = bool(ca.is_demo)
    elif att.entity_type == "compliance":
        rec = db.get(ComplianceRecord, eid)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Attachment parent record not found.")
        target_mine_id = rec.mine_id
        target_is_demo = bool(rec.is_demo)
    elif att.entity_type == "inspection":
        insp = db.get(Inspection, eid)
        if insp is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Attachment parent record not found.")
        target_mine_id = insp.mine_id
        target_is_demo = bool(insp.is_demo)
    elif att.entity_type == "ai_detection":
        ev = db.get(AIDetectionEvent, eid)
        if ev is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Attachment parent record not found.")
        target_mine_id = ev.mine_id
        target_is_demo = bool(ev.is_demo)
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this attachment.")

    if target_mine_id is None or ctx.user.mine_id is None or target_mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Attachment belongs to another mine.",
        )
    if ctx.is_demo_user and not target_is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration accounts cannot access operational attachments.",
        )


ALLOWED_UPLOAD_ENTITY_TYPES: set[str] = {
    "incident",
    "corrective_action",
    "compliance",
    "inspection",
    "ai_detection",
    "general",
}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    file: UploadFile = File(...),
    entity_type: str = Form(default="general"),
    entity_id: Optional[str] = Form(default=None),
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    entity_type = entity_type.strip().lower()
    if entity_type not in ALLOWED_UPLOAD_ENTITY_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported entity_type '{entity_type}'.",
        )
    cleaned_entity_id = entity_id.strip() if entity_id and entity_id.strip() else None

    if entity_type == "general" and cleaned_entity_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="General uploads cannot reference an entity_id.",
        )

    if not ctx.is_super_admin and entity_type in ENTITY_UPLOAD_PERMISSIONS:
        allowed_perms = ENTITY_UPLOAD_PERMISSIONS[entity_type]
        if not any(ctx.has_permission(p) for p in allowed_perms):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Not authorized to attach files for entity_type '{entity_type}'.",
            )

    target_incident: Optional[Incident] = None
    canonical_entity_id: Optional[str] = None
    if entity_type == "incident" and cleaned_entity_id:
        try:
            inc_uuid = uuid.UUID(cleaned_entity_id)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid incident entity_id.")
        target_incident = db.get(Incident, inc_uuid)
        if target_incident is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target incident not found.")
        if target_incident.status == "closed":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot attach files to a closed incident.",
            )
        if not ctx.is_super_admin:
            if ctx.is_worker_only and target_incident.reported_by != ctx.user.id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach files to another worker's incident.")
            if ctx.user.mine_id is None or target_incident.mine_id != ctx.user.mine_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Incident belongs to another mine.")
            if ctx.is_demo_user and not target_incident.is_demo:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot attach files to operational incidents.")
        canonical_entity_id = str(target_incident.id)
    elif cleaned_entity_id and entity_type in {"corrective_action", "compliance", "inspection", "ai_detection"}:
        try:
            ent_uuid = uuid.UUID(cleaned_entity_id)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid {entity_type} entity_id.")
        ent_mine_id: uuid.UUID | None = None
        ent_is_demo = False
        if entity_type == "corrective_action":
            ca = db.get(CorrectiveAction, ent_uuid)
            if ca is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target corrective action not found.")
            if not ctx.is_super_admin and (ctx.is_worker_only or ("site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1)) and ca.assigned_to != ctx.user.id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot attach files to another user's corrective action.")
            ent_mine_id = ca.mine_id
            ent_is_demo = bool(ca.is_demo)
        elif entity_type == "compliance":
            rec = db.get(ComplianceRecord, ent_uuid)
            if rec is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target compliance record not found.")
            ent_mine_id = rec.mine_id
            ent_is_demo = bool(rec.is_demo)
        elif entity_type == "inspection":
            insp = db.get(Inspection, ent_uuid)
            if insp is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target inspection not found.")
            if not ctx.is_super_admin and "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1 and insp.inspector_id != ctx.user.id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Site supervisors can only attach files to inspections assigned to them.")
            ent_mine_id = insp.mine_id
            ent_is_demo = bool(insp.is_demo)
        elif entity_type == "ai_detection":
            ev = db.get(AIDetectionEvent, ent_uuid)
            if ev is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target AI detection event not found.")
            ent_mine_id = ev.mine_id
            ent_is_demo = bool(ev.is_demo)
        if not ctx.is_super_admin:
            if ent_mine_id is None or ctx.user.mine_id is None or ent_mine_id != ctx.user.mine_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target entity belongs to another mine.")
            if ctx.is_demo_user and not ent_is_demo:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot attach files to operational records.")
        canonical_entity_id = str(ent_uuid)

    stored = await storage_service.save_upload(
        file,
        category=f"evidence_{entity_type}",
        allowed_types=ALL_ALLOWED_CONTENT_TYPES,
    )
    att = Attachment(
        uploaded_by=ctx.user.id,
        entity_type=entity_type,
        entity_id=canonical_entity_id,
        original_filename=stored.original_filename,
        stored_path=stored.stored_path,
        content_type=stored.content_type,
        file_size_bytes=stored.file_size_bytes,
        storage_backend=stored.storage_backend,
        checksum_sha256=stored.checksum_sha256,
    )
    db.add(att)
    db.flush()

    if target_incident is not None:
        db.add(
            IncidentHistory(
                incident_id=target_incident.id,
                changed_by=ctx.user.id,
                previous_status=target_incident.status,
                new_status=target_incident.status,
                action="evidence_attached",
                notes=f"Attached file: {att.original_filename}",
            )
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="attachment_uploaded",
        entity_type=entity_type,
        entity_id=str(att.id),
        new_state={"filename": att.original_filename, "target_entity_id": att.entity_id},
    )
    db.commit()
    return {
        "id": str(att.id),
        "original_filename": att.original_filename,
        "content_type": att.content_type,
        "file_size_bytes": att.file_size_bytes,
        "uploaded_by": str(att.uploaded_by),
        "created_at": att.created_at.isoformat(),
    }


@router.get("/{attachment_id}/download")
def download_attachment(
    attachment_id: uuid.UUID,
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    att = db.get(Attachment, attachment_id)
    if att is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.")
    _ensure_attachment_access(db, ctx, att)
    path = storage_service.resolve_path(att.stored_path)
    return FileResponse(path=path, filename=att.original_filename, media_type=att.content_type)


@router.get("/ai-media/{folder}/{filename}")
def get_ai_media(
    folder: str,
    filename: str,
    ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:view")),
    db: Session = Depends(get_db),
):
    if folder not in {"ai_uploads", "ai_annotated"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media folder.")
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media filename.")
    rel_path = f"{folder}/{filename}"
    ev = db.scalar(
        select(AIDetectionEvent).where(
            or_(
                AIDetectionEvent.media_path == rel_path,
                AIDetectionEvent.annotated_media_path == rel_path,
            )
        )
    )
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI media is not linked to any detection event.",
        )
    if not ctx.is_super_admin:
        if ctx.user.mine_id is None or ev.mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="AI media belongs to another mine.",
            )
        if ctx.is_demo_user and not ev.is_demo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Demonstration accounts cannot access operational AI media.",
            )
    path = storage_service.resolve_path(rel_path)
    return FileResponse(path=path)
