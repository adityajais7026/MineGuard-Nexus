from datetime import datetime, timedelta, timezone
import hashlib
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.ai.detector import (
    COCO_MONITORED_CLASSES,
    ModelIncompatibleError,
    ModelNotProvisionedError,
    ModelRuntimeUnavailableError,
    UnsupportedMediaError,
    infer_incident_category_from_detections,
    safety_detector,
)
from app.ai.violation_analyzer import (
    analyze_safety_violations,
    sync_analysis_review_status,
    validate_required_ppe,
)
from app.api.deps import CurrentUserContext, ensure_demo_target_user, require_permissions
from app.core.config import get_settings
from app.core.database import get_db
from app.models import AIDetectionEvent, Incident, IncidentAssignment, IncidentHistory, Mine, MineLocation, User
from app.schemas.operations import AIDetectionReviewRequest
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users
from app.services.storage_service import ALLOWED_IMAGE_TYPES, ALLOWED_VIDEO_TYPES, storage_service

router = APIRouter(prefix="/ai-monitoring", tags=["AI Safety Monitoring"])


def _load_linked_incidents_map(db: Session, event_ids: list[uuid.UUID]) -> dict[uuid.UUID, Incident]:
    if not event_ids:
        return {}
    incidents = db.scalars(
        select(Incident)
        .options(selectinload(Incident.assignee))
        .where(Incident.ai_detection_event_id.in_(event_ids))
        .order_by(Incident.created_at.desc())
    ).all()
    mapping: dict[uuid.UUID, Incident] = {}
    for inc in incidents:
        if inc.ai_detection_event_id and inc.ai_detection_event_id not in mapping:
            mapping[inc.ai_detection_event_id] = inc
    return mapping


def _pack_detections_payload(detections: list[dict], analysis: dict) -> dict:
    """Persist both raw detections and grounded violation analysis in the existing JSON column."""
    return {
        "schema_version": "2.0",
        "detections": detections,
        "violation_analysis": analysis,
    }


def _extract_detections(ev: AIDetectionEvent) -> list[dict]:
    raw = ev.detections_json
    if isinstance(raw, dict):
        items = raw.get("detections")
        return list(items) if isinstance(items, list) else []
    if isinstance(raw, list):
        return raw
    return []


def _resolve_violation_analysis(ev: AIDetectionEvent) -> dict:
    raw = ev.detections_json
    if isinstance(raw, dict):
        persisted = raw.get("violation_analysis")
        if isinstance(persisted, dict) and persisted.get("schema_version"):
            return sync_analysis_review_status(persisted, ev.review_status)

    # Backwards-compatible grounded reconstruction for legacy list-formatted historical/demo records
    inferred_classes = sorted(set(COCO_MONITORED_CLASSES) | set(ev.detected_classes or []))
    reconstructed = analyze_safety_violations(
        _extract_detections(ev),
        supported_classes=inferred_classes,
        model_name=ev.model_name,
        conf_threshold=get_settings().AI_CONFIDENCE_THRESHOLD,
        frames_sampled=1,
        review_status=ev.review_status,
    )
    reconstructed["reconstructed_from_legacy_record"] = True
    return sync_analysis_review_status(reconstructed, ev.review_status)


def _serialize_event(ev: AIDetectionEvent, linked_inc: Optional[Incident] = None) -> dict:
    extracted_dets = _extract_detections(ev)
    if ev.source_type == "demo_simulation":
        inference_status = "simulated_demo"
    elif extracted_dets:
        inference_status = "completed_with_detections"
    else:
        inference_status = "completed_no_detections"
    return {
        "id": str(ev.id),
        "event_code": ev.event_code,
        "source_type": ev.source_type,
        "inference_status": inference_status,
        "camera_label": ev.camera_label,
        "model_name": ev.model_name,
        "model_version": ev.model_version,
        "media_path": ev.media_path,
        "annotated_media_path": ev.annotated_media_path,
        "mine_id": str(ev.mine_id),
        "mine_name": ev.mine.name if ev.mine else None,
        "location_id": str(ev.location_id) if ev.location_id else None,
        "location_name": ev.location.name if ev.location else None,
        "uploaded_by": str(ev.uploaded_by),
        "uploader_name": ev.uploader.full_name if ev.uploader else None,
        "reviewed_by": str(ev.reviewed_by) if ev.reviewed_by else None,
        "reviewer_name": ev.reviewer.full_name if ev.reviewer else None,
        "detections": extracted_dets,
        "detected_classes": ev.detected_classes,
        "violation_flag": ev.violation_flag,
        "violation_summary": ev.violation_summary,
        "violation_analysis": _resolve_violation_analysis(ev),
        "max_confidence": ev.max_confidence,
        "review_status": ev.review_status,
        "review_notes": ev.review_notes,
        "detected_at": ev.detected_at.isoformat(),
        "reviewed_at": ev.reviewed_at.isoformat() if ev.reviewed_at else None,
        "is_demo": ev.is_demo,
        "linked_incident_id": str(linked_inc.id) if linked_inc else None,
        "linked_incident_number": linked_inc.incident_number if linked_inc else None,
        "linked_incident_status": linked_inc.status if linked_inc else None,
        "linked_incident_category": linked_inc.category if linked_inc else None,
        "linked_assignee_name": (
            linked_inc.assignee.full_name if linked_inc and linked_inc.assignee else None
        ),
    }


def _file_sha256(rel_path: str) -> Optional[str]:
    try:
        abs_path = storage_service.resolve_path(rel_path)
    except HTTPException:
        return None
    if not abs_path.exists():
        return None
    return hashlib.sha256(abs_path.read_bytes()).hexdigest()


def _find_recent_duplicate(
    db: Session,
    *,
    mine_id: uuid.UUID,
    location_id: Optional[uuid.UUID],
    camera_label: Optional[str],
    upload_checksum: str,
    window_seconds: int,
    required_ppe: Optional[list[str]] = None,
) -> Optional[AIDetectionEvent]:
    if window_seconds <= 0:
        return None
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    stmt = (
        select(AIDetectionEvent)
        .options(
            selectinload(AIDetectionEvent.mine),
            selectinload(AIDetectionEvent.location),
            selectinload(AIDetectionEvent.uploader),
            selectinload(AIDetectionEvent.reviewer),
        )
        .where(
            AIDetectionEvent.mine_id == mine_id,
            AIDetectionEvent.review_status != "dismissed",
            AIDetectionEvent.detected_at >= cutoff,
        )
        .order_by(AIDetectionEvent.detected_at.desc())
        .limit(15)
    )
    if location_id is not None:
        stmt = stmt.where(AIDetectionEvent.location_id == location_id)
    if camera_label:
        stmt = stmt.where(AIDetectionEvent.camera_label == camera_label)

    for candidate in db.scalars(stmt).all():
        if candidate.media_path and _file_sha256(candidate.media_path) == upload_checksum:
            if required_ppe is not None:
                raw_json = candidate.detections_json if isinstance(candidate.detections_json, dict) else {}
                prev_analysis = raw_json.get("violation_analysis") if isinstance(raw_json.get("violation_analysis"), dict) else {}
                prev_req = prev_analysis.get("required_ppe_evaluated")
                if prev_req is not None and sorted(prev_req) != sorted(required_ppe):
                    continue
            return candidate
    return None


@router.get("/model-info")
def get_model_info(ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:view"))):
    return safety_detector.get_model_metadata()


@router.get("/events")
def list_detection_events(
    review_status: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    violation_only: bool = Query(default=False),
    min_confidence: Optional[float] = Query(default=None, ge=0.0, le=1.0),
    search: Optional[str] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:view")),
    db: Session = Depends(get_db),
):
    stmt = select(AIDetectionEvent).options(
        selectinload(AIDetectionEvent.mine),
        selectinload(AIDetectionEvent.location),
        selectinload(AIDetectionEvent.uploader),
        selectinload(AIDetectionEvent.reviewer),
    )
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view AI detection events belonging to another mine.",
            )
        stmt = stmt.where(AIDetectionEvent.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(AIDetectionEvent.mine_id == mine_id)

    if review_status:
        stmt = stmt.where(AIDetectionEvent.review_status == review_status)
    if violation_only:
        stmt = stmt.where(AIDetectionEvent.violation_flag.is_(True))
    if min_confidence is not None:
        stmt = stmt.where(AIDetectionEvent.max_confidence >= min_confidence)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                AIDetectionEvent.event_code.ilike(like),
                AIDetectionEvent.camera_label.ilike(like),
                AIDetectionEvent.violation_summary.ilike(like),
            )
        )

    rows = db.scalars(stmt.order_by(AIDetectionEvent.detected_at.desc())).all()
    inc_map = _load_linked_incidents_map(db, [r.id for r in rows])
    return {
        "items": [_serialize_event(r, inc_map.get(r.id)) for r in rows],
        "total": len(rows),
    }


@router.get("/events/{event_id}")
def get_detection_event(
    event_id: uuid.UUID,
    ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:view")),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(AIDetectionEvent)
        .options(
            selectinload(AIDetectionEvent.mine),
            selectinload(AIDetectionEvent.location),
            selectinload(AIDetectionEvent.uploader),
            selectinload(AIDetectionEvent.reviewer),
        )
        .where(AIDetectionEvent.id == event_id)
    )
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Detection event not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and event.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot view AI detection events belonging to another mine.",
        )
    inc_map = _load_linked_incidents_map(db, [event.id])
    return _serialize_event(event, inc_map.get(event.id))


@router.post("/analyze", status_code=status.HTTP_201_CREATED)
async def analyze_safety_media(
    file: UploadFile = File(...),
    mine_id: uuid.UUID = Form(...),
    location_id: Optional[uuid.UUID] = Form(default=None),
    camera_label: Optional[str] = Form(default=None),
    confidence_threshold: Optional[float] = Form(default=None),
    required_ppe: Optional[str] = Form(default=None),
    allow_duplicate: bool = Form(default=False),
    ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:upload")),
    db: Session = Depends(get_db),
):
    mine_obj = db.get(Mine, mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot upload AI media for another mine.")
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demonstration accounts cannot write to operational mines.")
    if location_id is not None:
        loc = db.get(MineLocation, location_id)
        if loc is None or loc.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location_id or location does not belong to the specified mine.",
            )
    if confidence_threshold is not None and not (0.10 <= confidence_threshold <= 0.95):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="confidence_threshold must be between 0.10 and 0.95.",
        )

    cleaned_camera = camera_label.strip() if camera_label else None
    if cleaned_camera and len(cleaned_camera) > 120:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="camera_label must be 120 characters or fewer.",
        )

    resolved_required_ppe: Optional[list[str]] = None
    if required_ppe is not None:
        model_meta = safety_detector.get_model_metadata()
        if model_meta.get("model_available"):
            try:
                resolved_required_ppe = validate_required_ppe(
                    required_ppe,
                    model_meta.get("capabilities") or {},
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc

    stored = await storage_service.save_upload(
        file,
        category="ai_uploads",
        allowed_types=ALLOWED_IMAGE_TYPES | ALLOWED_VIDEO_TYPES,
    )

    # Deduplicate identical media uploads for the same mine/location/camera within dedup window
    settings = get_settings()
    if not allow_duplicate:
        existing_dup = _find_recent_duplicate(
            db,
            mine_id=mine_id,
            location_id=location_id,
            camera_label=cleaned_camera,
            upload_checksum=stored.checksum_sha256,
            window_seconds=settings.AI_DEDUP_WINDOW_SECONDS,
            required_ppe=resolved_required_ppe,
        )
        if existing_dup is not None:
            try:
                stored.absolute_path.unlink(missing_ok=True)
            except OSError:
                pass
            inc_map = _load_linked_incidents_map(db, [existing_dup.id])
            serialized_dup = _serialize_event(existing_dup, inc_map.get(existing_dup.id))
            return {
                "event": serialized_dup,
                "inference_status": serialized_dup["inference_status"],
                "model_metadata": safety_detector.get_model_metadata(),
                "deduplicated": True,
                "dedup_notice": f"Identical media was already analyzed as {existing_dup.event_code} within the last {settings.AI_DEDUP_WINDOW_SECONDS}s.",
            }

    is_video = stored.content_type in ALLOWED_VIDEO_TYPES
    source_type = "video_upload" if is_video else "image_upload"

    try:
        infer_kwargs: dict = {"conf_threshold": confidence_threshold}
        if resolved_required_ppe is not None:
            infer_kwargs["required_ppe"] = resolved_required_ppe
        result = (
            safety_detector.analyze_video(stored.absolute_path, **infer_kwargs)
            if is_video
            else safety_detector.analyze_image(stored.absolute_path, **infer_kwargs)
        )
    except (ModelNotProvisionedError, FileNotFoundError) as exc:
        try:
            stored.absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "AI model weights are not provisioned on this server. "
                "Provide a licensed ONNX model in backend/weights/, configure AI_MODEL_PATH, "
                "or set AI_MODEL_URL + AI_MODEL_SHA256."
            ),
        ) from exc
    except (ModelRuntimeUnavailableError, ImportError) as exc:
        try:
            stored.absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "PyTorch (.pt) inference requires the optional 'ultralytics' package. "
                "Export the model to ONNX (.onnx) for OpenCV DNN inference or install ultralytics."
            ),
        ) from exc
    except ModelIncompatibleError as exc:
        try:
            stored.absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Configured AI model is incompatible or failed to load: {exc}",
        ) from exc
    except (UnsupportedMediaError, ValueError) as exc:
        try:
            stored.absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        try:
            stored.absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI inference failed: {exc}",
        ) from exc

    resolved_analysis = result.violation_analysis or analyze_safety_violations(
        result.detections,
        supported_classes=result.supported_classes,
        model_name=result.model_name,
        conf_threshold=result.confidence_threshold_used,
        frames_sampled=result.frames_sampled,
        review_status="pending_review",
    )

    code = f"AI-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    event = AIDetectionEvent(
        event_code=code,
        source_type=source_type,
        camera_label=cleaned_camera,
        model_name=result.model_name,
        model_version=result.model_version,
        media_path=stored.stored_path,
        annotated_media_path=result.annotated_media_path,
        mine_id=mine_id,
        location_id=location_id,
        uploaded_by=ctx.user.id,
        detections_json=_pack_detections_payload(result.detections, resolved_analysis),
        detected_classes=result.detected_classes,
        violation_flag=result.violation_flag,
        violation_summary=result.violation_summary,
        max_confidence=result.max_confidence,
        review_status="pending_review",
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(event)
    db.flush()

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="ai_detection_analyzed",
        entity_type="ai_detection_event",
        entity_id=str(event.id),
        new_state={
            "event_code": code,
            "model": result.model_name,
            "detected_classes": result.detected_classes,
            "violation_flag": result.violation_flag,
            "confidence_threshold": result.confidence_threshold_used,
        },
    )

    if result.violation_flag:
        safety_officers = find_users_by_roles_and_mine(db, ["safety_officer"], mine_id)
        await notify_users(
            db,
            user_ids=safety_officers,
            event_type="critical_ai_detection",
            priority="high",
            title=f"AI Detection Requires Review: {code}",
            message=result.violation_summary or "Safety vision inference flagged objects for review.",
            entity_type="ai_detection_event",
            entity_id=str(event.id),
        )

    db.commit()
    loaded = db.scalar(
        select(AIDetectionEvent)
        .options(
            selectinload(AIDetectionEvent.mine),
            selectinload(AIDetectionEvent.location),
            selectinload(AIDetectionEvent.uploader),
            selectinload(AIDetectionEvent.reviewer),
        )
        .where(AIDetectionEvent.id == event.id)
    )
    serialized = _serialize_event(loaded, None)
    return {
        "event": serialized,
        "inference_status": serialized["inference_status"],
        "model_metadata": safety_detector.get_model_metadata(),
        "deduplicated": False,
    }


@router.post("/events/{event_id}/review")
async def review_detection_event(
    event_id: uuid.UUID,
    payload: AIDetectionReviewRequest,
    ctx: CurrentUserContext = Depends(require_permissions("ai_monitoring:review")),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(AIDetectionEvent)
        .options(
            selectinload(AIDetectionEvent.mine),
            selectinload(AIDetectionEvent.location),
            selectinload(AIDetectionEvent.uploader),
            selectinload(AIDetectionEvent.reviewer),
        )
        .where(AIDetectionEvent.id == event_id)
    )
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Detection event not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and event.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot review detection events for another mine.")

    assignee: Optional[User] = None
    if payload.assigned_to is not None:
        assignee = db.get(User, payload.assigned_to)
        if assignee is None or assignee.status != "active":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or inactive assignee.")
        ensure_demo_target_user(ctx, assignee)
        if assignee.mine_id is not None and assignee.mine_id != event.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Assigned officer/supervisor belongs to a different mine.",
            )

    prev_status = event.review_status
    event.review_status = payload.review_status
    event.review_notes = payload.review_notes.strip() if payload.review_notes else None
    event.reviewed_by = ctx.user.id
    event.reviewed_at = datetime.now(timezone.utc)
    if isinstance(event.detections_json, dict) and isinstance(event.detections_json.get("violation_analysis"), dict):
        synced_analysis = sync_analysis_review_status(
            event.detections_json["violation_analysis"], payload.review_status
        )
        event.detections_json = _pack_detections_payload(_extract_detections(event), synced_analysis)

    existing_inc = db.scalar(
        select(Incident)
        .options(selectinload(Incident.assignee))
        .where(Incident.ai_detection_event_id == event.id)
    )

    created_incident_id: str | None = str(existing_inc.id) if existing_inc else None
    created_incident_number: str | None = existing_inc.incident_number if existing_inc else None
    linked_inc: Optional[Incident] = existing_inc

    if payload.review_status == "confirmed_violation" and payload.create_incident and existing_inc is None:
        meta = safety_detector.get_model_metadata()
        analysis_category = None
        persisted_analysis = _resolve_violation_analysis(event)
        for finding in persisted_analysis.get("findings") or []:
            if finding.get("finding_type") == "supported_violation" and finding.get("incident_category"):
                analysis_category = str(finding["incident_category"])
                break
        resolved_category = (
            payload.incident_category
            or analysis_category
            or infer_incident_category_from_detections(
                event.detected_classes,
                ppe_model_configured=bool(meta.get("ppe_model_configured")),
            )
        )
        inc_num = f"INC-AI-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
        inc_status = "assigned" if assignee is not None else "under_review"
        inc = Incident(
            incident_number=inc_num,
            title=(payload.incident_title.strip() if payload.incident_title else None)
            or f"Confirmed AI Safety Alert ({event.event_code})",
            description=(
                f"Generated from human-verified AI detection event {event.event_code}. "
                f"Model: {event.model_name}. Detected classes: {', '.join(event.detected_classes) or 'None'}. "
                f"Reviewer notes: {event.review_notes or 'Violation confirmed by Safety Officer.'}"
            ),
            category=resolved_category,
            severity=payload.incident_severity,
            priority="high" if payload.incident_severity in {"high", "critical"} else "medium",
            status=inc_status,
            mine_id=event.mine_id,
            department_id=event.location.department_id if event.location else None,
            location_id=event.location_id,
            reported_by=ctx.user.id,
            assigned_to=assignee.id if assignee else None,
            ai_detection_event_id=event.id,
            is_demo=event.is_demo,
        )
        db.add(inc)
        db.flush()

        if assignee is not None:
            db.add(
                IncidentAssignment(
                    incident_id=inc.id,
                    assigned_to=assignee.id,
                    assigned_by=ctx.user.id,
                    assignment_role="supervisor",
                    notes=f"Assigned during AI review of {event.event_code}.",
                    is_active=True,
                )
            )

        db.add(
            IncidentHistory(
                incident_id=inc.id,
                changed_by=ctx.user.id,
                previous_status=None,
                new_status=inc_status,
                action="created_from_ai_review",
                notes=(
                    f"Escalated after human verification of {event.event_code} (category: {resolved_category})"
                    + (f" and assigned to {assignee.full_name}." if assignee else ".")
                ),
            )
        )
        created_incident_id = str(inc.id)
        created_incident_number = inc.incident_number
        linked_inc = db.scalar(
            select(Incident).options(selectinload(Incident.assignee)).where(Incident.id == inc.id)
        )

        # Role-specific notification delivery: Safety Officers, Mine Manager, and assigned Site Supervisor
        notify_targets = set(find_users_by_roles_and_mine(db, ["mine_manager", "safety_officer"], event.mine_id))
        if assignee is not None:
            notify_targets.add(assignee.id)
        await notify_users(
            db,
            user_ids=list(notify_targets),
            event_type="new_safety_incident",
            priority="critical" if payload.incident_severity == "critical" else "high",
            title=f"AI Safety Alert Escalated: {inc_num}",
            message=inc.title,
            entity_type="incident",
            entity_id=str(inc.id),
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="ai_detection_reviewed",
        entity_type="ai_detection_event",
        entity_id=str(event.id),
        previous_state={"review_status": prev_status},
        new_state={
            "review_status": event.review_status,
            "incident_id": created_incident_id,
            "assigned_to": str(assignee.id) if assignee else None,
        },
    )
    db.commit()
    return {
        "event": _serialize_event(event, linked_inc),
        "created_incident_id": created_incident_id,
        "created_incident_number": created_incident_number,
    }
