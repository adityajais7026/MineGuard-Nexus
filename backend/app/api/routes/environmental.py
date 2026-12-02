from datetime import datetime, timezone
import random
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import AlertThreshold, EnvironmentalReading, EnvironmentalSensor, Mine, MineLocation
from app.schemas.operations import (
    EnvironmentalAlertAcknowledgeRequest,
    EnvironmentalSensorCreate,
    EnvironmentalSensorUpdate,
    SensorReadingIngest,
    ThresholdCreate,
    ThresholdUpdate,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import find_users_by_roles_and_mine, notify_users

router = APIRouter(prefix="/environmental", tags=["Environmental Monitoring"])

# Standard coal-mine environmental parameters supported by MineGuard Nexus
PARAMETER_DEFAULTS: dict[str, dict[str, object]] = {
    "pm2_5": {"label": "PM2.5 Particulate Matter", "unit": "µg/m3", "sim_range": (25.0, 58.0, 92.0)},
    "pm10": {"label": "PM10 Respirable Dust", "unit": "µg/m3", "sim_range": (45.0, 95.0, 165.0)},
    "co": {"label": "Carbon Monoxide (CO)", "unit": "ppm", "sim_range": (6.0, 26.0, 54.0)},
    "carbon_monoxide": {"label": "Carbon Monoxide (CO)", "unit": "ppm", "sim_range": (8.0, 27.0, 56.0)},
    "co2": {"label": "Carbon Dioxide (CO2)", "unit": "% v/v", "sim_range": (0.08, 0.38, 0.72)},
    "methane": {"label": "Methane (CH4)", "unit": "% v/v", "sim_range": (0.35, 0.85, 1.38)},
    "oxygen": {"label": "Oxygen (O2)", "unit": "% v/v", "sim_range": (19.6, 20.8, 18.7)},
    "temperature": {"label": "Ambient Temperature", "unit": "°C", "sim_range": (27.5, 31.0, 35.4)},
    "humidity": {"label": "Relative Humidity", "unit": "%", "sim_range": (64.0, 84.0, 96.0)},
    "noise": {"label": "Workplace Noise Level", "unit": "dB(A)", "sim_range": (68.0, 83.0, 94.5)},
    "water_quality": {"label": "Mine Discharge Water Quality (pH)", "unit": "pH", "sim_range": (6.7, 8.1, 4.9)},
    "dust": {"label": "Respirable Coal Dust", "unit": "mg/m3", "sim_range": (0.85, 1.6, 2.35)},
    "air_quality": {"label": "Air Quality Index (AQI)", "unit": "AQI", "sim_range": (90.0, 160.0, 270.0)},
}


def _validate_threshold_bounds(
    warning_min: Optional[float],
    warning_max: Optional[float],
    critical_min: Optional[float],
    critical_max: Optional[float],
) -> None:
    if warning_min is None and warning_max is None and critical_min is None and critical_max is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Specify at least one warning or critical threshold limit.",
        )
    if warning_max is not None and critical_max is not None and warning_max > critical_max:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="warning_max cannot be greater than critical_max.",
        )
    if warning_min is not None and critical_min is not None and warning_min < critical_min:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="warning_min cannot be lower than critical_min.",
        )
    if warning_min is not None and warning_max is not None and warning_min >= warning_max:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="warning_min must be less than warning_max.",
        )


def _evaluate_alert_level(db: Session, parameter_type: str, mine_id: uuid.UUID, value: float) -> str:
    # Prefer mine-specific active threshold before falling back to global threshold
    threshold = db.scalar(
        select(AlertThreshold).where(
            AlertThreshold.parameter_type == parameter_type,
            AlertThreshold.is_active.is_(True),
            AlertThreshold.mine_id == mine_id,
        )
    )
    if threshold is None:
        threshold = db.scalar(
            select(AlertThreshold).where(
                AlertThreshold.parameter_type == parameter_type,
                AlertThreshold.is_active.is_(True),
                AlertThreshold.mine_id.is_(None),
            )
        )
    if threshold is None:
        return "normal"

    if threshold.critical_max is not None and value >= threshold.critical_max:
        return "critical"
    if threshold.critical_min is not None and value <= threshold.critical_min:
        return "critical"
    if threshold.warning_max is not None and value >= threshold.warning_max:
        return "warning"
    if threshold.warning_min is not None and value <= threshold.warning_min:
        return "warning"
    return "normal"


def _serialize_sensor(s: EnvironmentalSensor, latest: Optional[EnvironmentalReading]) -> dict:
    return {
        "id": str(s.id),
        "sensor_code": s.sensor_code,
        "name": s.name,
        "parameter_type": s.parameter_type,
        "unit": s.unit,
        "mine_id": str(s.mine_id),
        "mine_name": s.mine.name if s.mine else None,
        "location_id": str(s.location_id) if s.location_id else None,
        "location_name": s.location.name if s.location else None,
        "data_source": s.data_source,
        "status": s.status,
        "is_demo": s.is_demo,
        "latest_reading_id": str(latest.id) if latest else None,
        "latest_value": latest.value if latest else None,
        "latest_alert_level": latest.alert_level if latest else "normal",
        "latest_is_simulated": latest.is_simulated if latest else (s.data_source == "simulated"),
        "latest_notes": latest.notes if latest else None,
        "latest_acknowledged": bool(latest and latest.notes and "[ACKNOWLEDGED" in latest.notes),
        "last_reading_at": latest.recorded_at.isoformat() if latest else None,
    }


def _serialize_threshold(t: AlertThreshold) -> dict:
    return {
        "id": str(t.id),
        "mine_id": str(t.mine_id) if t.mine_id else None,
        "parameter_type": t.parameter_type,
        "unit": t.unit,
        "warning_min": t.warning_min,
        "warning_max": t.warning_max,
        "critical_min": t.critical_min,
        "critical_max": t.critical_max,
        "regulatory_reference": t.regulatory_reference,
        "is_active": t.is_active,
    }


@router.get("/sensors")
def list_sensors(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    parameter_type: Optional[str] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("environmental:view")),
    db: Session = Depends(get_db),
):
    stmt = select(EnvironmentalSensor).options(
        selectinload(EnvironmentalSensor.mine),
        selectinload(EnvironmentalSensor.location),
    )
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view sensors belonging to another mine.",
            )
        stmt = stmt.where(EnvironmentalSensor.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(EnvironmentalSensor.mine_id == mine_id)

    if parameter_type:
        stmt = stmt.where(EnvironmentalSensor.parameter_type == parameter_type)

    sensors = db.scalars(stmt.order_by(EnvironmentalSensor.sensor_code)).all()
    results = []
    for s in sensors:
        latest = db.scalar(
            select(EnvironmentalReading)
            .where(EnvironmentalReading.sensor_id == s.id)
            .order_by(EnvironmentalReading.recorded_at.desc())
            .limit(1)
        )
        results.append(_serialize_sensor(s, latest))
    return {"items": results, "total": len(results)}


@router.post("/sensors", status_code=status.HTTP_201_CREATED)
def create_sensor(
    payload: EnvironmentalSensorCreate,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:manage_thresholds")),
    db: Session = Depends(get_db),
):
    mine_obj = db.get(Mine, payload.mine_id)
    if mine_obj is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot register sensors for another mine.",
        )
    if ctx.is_demo_user and not mine_obj.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration accounts cannot write to operational mines.",
        )
    if payload.location_id is not None:
        loc = db.get(MineLocation, payload.location_id)
        if loc is None or loc.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location_id or location does not belong to the specified mine.",
            )

    code = payload.sensor_code.strip().upper()
    if db.scalar(select(EnvironmentalSensor).where(EnvironmentalSensor.sensor_code == code)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Sensor code '{code}' already exists.",
        )

    sensor = EnvironmentalSensor(
        sensor_code=code,
        name=payload.name.strip(),
        parameter_type=payload.parameter_type,
        unit=payload.unit.strip(),
        mine_id=payload.mine_id,
        location_id=payload.location_id,
        data_source="simulated" if (ctx.is_demo_user or mine_obj.is_demo) else payload.data_source,
        status=payload.status,
        is_demo=bool(ctx.is_demo_user or mine_obj.is_demo),
    )
    db.add(sensor)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="environmental_sensor_created",
        entity_type="environmental_sensor",
        entity_id=str(sensor.id),
        new_state={
            "sensor_code": sensor.sensor_code,
            "parameter_type": sensor.parameter_type,
            "mine_id": str(sensor.mine_id),
            "data_source": sensor.data_source,
        },
    )
    db.commit()
    loaded = db.scalar(
        select(EnvironmentalSensor)
        .options(selectinload(EnvironmentalSensor.mine), selectinload(EnvironmentalSensor.location))
        .where(EnvironmentalSensor.id == sensor.id)
    )
    return _serialize_sensor(loaded, None)


@router.patch("/sensors/{sensor_id}")
def update_sensor(
    sensor_id: uuid.UUID,
    payload: EnvironmentalSensorUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:manage_thresholds")),
    db: Session = Depends(get_db),
):
    sensor = db.scalar(
        select(EnvironmentalSensor)
        .options(selectinload(EnvironmentalSensor.mine), selectinload(EnvironmentalSensor.location))
        .where(EnvironmentalSensor.id == sensor_id)
    )
    if sensor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and sensor.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify sensors belonging to another mine.",
        )

    prev = {"name": sensor.name, "status": sensor.status, "data_source": sensor.data_source}
    fields = payload.model_fields_set
    if payload.name is not None:
        sensor.name = payload.name.strip()
    if "location_id" in fields:
        if payload.location_id is not None:
            loc = db.get(MineLocation, payload.location_id)
            if loc is None or loc.mine_id != sensor.mine_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid location_id or location does not belong to this mine.",
                )
        sensor.location_id = payload.location_id
    if payload.data_source is not None:
        sensor.data_source = payload.data_source
    if payload.status is not None:
        sensor.status = payload.status

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="environmental_sensor_updated",
        entity_type="environmental_sensor",
        entity_id=str(sensor.id),
        previous_state=prev,
        new_state={"name": sensor.name, "status": sensor.status, "data_source": sensor.data_source},
    )
    db.commit()
    latest = db.scalar(
        select(EnvironmentalReading)
        .where(EnvironmentalReading.sensor_id == sensor.id)
        .order_by(EnvironmentalReading.recorded_at.desc())
        .limit(1)
    )
    db.refresh(sensor)
    return _serialize_sensor(sensor, latest)


@router.get("/readings")
def list_readings(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    parameter_type: Optional[str] = Query(default=None),
    sensor_id: Optional[uuid.UUID] = Query(default=None),
    alert_level: Optional[str] = Query(default=None),
    limit: int = Query(default=60, ge=1, le=200),
    ctx: CurrentUserContext = Depends(require_permissions("environmental:view")),
    db: Session = Depends(get_db),
):
    stmt = select(EnvironmentalReading)
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view readings belonging to another mine.",
            )
        stmt = stmt.where(EnvironmentalReading.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(EnvironmentalReading.mine_id == mine_id)

    if parameter_type:
        stmt = stmt.where(EnvironmentalReading.parameter_type == parameter_type)
    if sensor_id:
        stmt = stmt.where(EnvironmentalReading.sensor_id == sensor_id)
    if alert_level:
        stmt = stmt.where(EnvironmentalReading.alert_level == alert_level)

    rows = db.scalars(stmt.order_by(EnvironmentalReading.recorded_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "sensor_id": str(r.sensor_id),
                "mine_id": str(r.mine_id),
                "parameter_type": r.parameter_type,
                "value": r.value,
                "unit": r.unit,
                "alert_level": r.alert_level,
                "is_simulated": r.is_simulated,
                "source_protocol": r.source_protocol,
                "notes": r.notes,
                "recorded_at": r.recorded_at.isoformat(),
            }
            for r in reversed(rows)
        ]
    }


@router.get("/thresholds")
def list_thresholds(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("environmental:view")),
    db: Session = Depends(get_db),
):
    stmt = select(AlertThreshold)
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view alert thresholds belonging to another mine.",
            )
        stmt = stmt.where((AlertThreshold.mine_id == ctx.user.mine_id) | (AlertThreshold.mine_id.is_(None)))
    elif mine_id is not None:
        stmt = stmt.where((AlertThreshold.mine_id == mine_id) | (AlertThreshold.mine_id.is_(None)))

    rows = db.scalars(stmt.order_by(AlertThreshold.parameter_type)).all()
    return [_serialize_threshold(t) for t in rows]


@router.post("/thresholds", status_code=status.HTTP_201_CREATED)
def create_threshold(
    payload: ThresholdCreate,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:manage_thresholds")),
    db: Session = Depends(get_db),
):
    _validate_threshold_bounds(
        payload.warning_min, payload.warning_max, payload.critical_min, payload.critical_max
    )

    target_mine_id = payload.mine_id
    if not ctx.is_super_admin:
        if ctx.user.mine_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operational officers must be assigned to a mine to create alert thresholds.",
            )
        if target_mine_id is not None and target_mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot create alert thresholds for another mine.",
            )
        target_mine_id = ctx.user.mine_id
    elif target_mine_id is not None and db.get(Mine, target_mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")

    dup_stmt = select(AlertThreshold).where(AlertThreshold.parameter_type == payload.parameter_type)
    if target_mine_id is None:
        dup_stmt = dup_stmt.where(AlertThreshold.mine_id.is_(None))
    else:
        dup_stmt = dup_stmt.where(AlertThreshold.mine_id == target_mine_id)
    if db.scalar(dup_stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A threshold for '{payload.parameter_type}' already exists for this scope. Update it instead.",
        )

    th = AlertThreshold(
        parameter_type=payload.parameter_type,
        mine_id=target_mine_id,
        unit=payload.unit.strip(),
        warning_min=payload.warning_min,
        warning_max=payload.warning_max,
        critical_min=payload.critical_min,
        critical_max=payload.critical_max,
        regulatory_reference=payload.regulatory_reference.strip() if payload.regulatory_reference else None,
        is_active=payload.is_active,
        updated_by=ctx.user.id,
    )
    db.add(th)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="alert_threshold_created",
        entity_type="alert_threshold",
        entity_id=str(th.id),
        new_state={
            "parameter_type": th.parameter_type,
            "mine_id": str(th.mine_id) if th.mine_id else None,
            "warning_max": th.warning_max,
            "critical_max": th.critical_max,
        },
    )
    db.commit()
    return _serialize_threshold(th)


@router.put("/thresholds/{threshold_id}")
def update_threshold(
    threshold_id: uuid.UUID,
    payload: ThresholdUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:manage_thresholds")),
    db: Session = Depends(get_db),
):
    th = db.get(AlertThreshold, threshold_id)
    if th is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Threshold not found.")
    if not ctx.is_super_admin:
        if th.mine_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Administrators can modify global thresholds; create a mine-specific threshold instead.",
            )
        if ctx.user.mine_id is not None and th.mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot update alert thresholds for another mine.",
            )

    _validate_threshold_bounds(
        payload.warning_min, payload.warning_max, payload.critical_min, payload.critical_max
    )

    prev = {
        "warning_max": th.warning_max,
        "critical_max": th.critical_max,
        "warning_min": th.warning_min,
        "critical_min": th.critical_min,
        "is_active": th.is_active,
    }
    th.warning_min = payload.warning_min
    th.warning_max = payload.warning_max
    th.critical_min = payload.critical_min
    th.critical_max = payload.critical_max
    if payload.regulatory_reference is not None:
        th.regulatory_reference = payload.regulatory_reference.strip() or None
    th.is_active = payload.is_active
    th.updated_by = ctx.user.id

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="alert_threshold_updated",
        entity_type="alert_threshold",
        entity_id=str(th.id),
        previous_state=prev,
        new_state={
            "warning_max": th.warning_max,
            "critical_max": th.critical_max,
            "warning_min": th.warning_min,
            "critical_min": th.critical_min,
            "is_active": th.is_active,
        },
    )
    db.commit()
    return _serialize_threshold(th)


@router.post("/readings/ingest", status_code=status.HTTP_201_CREATED)
async def ingest_reading(
    payload: SensorReadingIngest,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:ingest")),
    db: Session = Depends(get_db),
):
    """Ingest a sensor reading (supports API/MQTT bridge, manual field check, or explicit simulated reading)."""
    sensor = db.get(EnvironmentalSensor, payload.sensor_id)
    if sensor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and sensor.mine_id != ctx.user.mine_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot ingest readings for another mine's sensor.")

    is_simulated_reading = True if (ctx.is_demo_user or sensor.is_demo) else payload.is_simulated
    alert_level = _evaluate_alert_level(db, sensor.parameter_type, sensor.mine_id, payload.value)
    now = datetime.now(timezone.utc)
    reading = EnvironmentalReading(
        sensor_id=sensor.id,
        mine_id=sensor.mine_id,
        location_id=sensor.location_id,
        parameter_type=sensor.parameter_type,
        value=payload.value,
        unit=sensor.unit,
        alert_level=alert_level,
        is_simulated=is_simulated_reading,
        source_protocol=payload.source_protocol,
        notes=payload.notes,
        recorded_at=now,
    )
    db.add(reading)
    sensor.last_reading_at = now

    if alert_level in {"warning", "critical"}:
        officers = find_users_by_roles_and_mine(
            db, ["environmental_officer", "safety_officer", "mine_manager"], sensor.mine_id
        )
        sim_tag = "[SIMULATED] " if is_simulated_reading else ""
        await notify_users(
            db,
            user_ids=officers,
            event_type="environmental_threshold_violation",
            priority="critical" if alert_level == "critical" else "high",
            title=f"{sim_tag}{alert_level.upper()} Gas/Env Alert: {sensor.parameter_type.upper()}",
            message=f"{sensor.name} recorded {payload.value} {sensor.unit} (Level: {alert_level.upper()}).",
            entity_type="environmental_sensor",
            entity_id=str(sensor.id),
        )

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="environmental_reading_ingested",
        entity_type="environmental_reading",
        entity_id=str(sensor.id),
        new_state={
            "parameter_type": sensor.parameter_type,
            "value": payload.value,
            "alert_level": alert_level,
            "is_simulated": is_simulated_reading,
        },
    )
    db.commit()
    return {
        "id": str(reading.id),
        "sensor_code": sensor.sensor_code,
        "value": reading.value,
        "unit": reading.unit,
        "alert_level": reading.alert_level,
        "is_simulated": reading.is_simulated,
        "recorded_at": reading.recorded_at.isoformat(),
    }


@router.post("/readings/{reading_id}/acknowledge")
async def acknowledge_environmental_alert(
    reading_id: uuid.UUID,
    payload: EnvironmentalAlertAcknowledgeRequest,
    ctx: CurrentUserContext = Depends(require_permissions("environmental:view")),
    db: Session = Depends(get_db),
):
    """Acknowledge a warning or critical environmental reading with full audit logging."""
    if not (
        ctx.is_super_admin
        or ctx.has_permission("environmental:ingest")
        or ctx.has_permission("environmental:manage_thresholds")
        or ctx.has_permission("environmental:reports")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to acknowledge environmental alerts.",
        )

    reading = db.get(EnvironmentalReading, reading_id)
    if reading is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environmental reading not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and reading.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot acknowledge environmental alerts belonging to another mine.",
        )
    if reading.alert_level not in {"warning", "critical"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only warning or critical environmental readings can be acknowledged.",
        )

    sensor = db.get(EnvironmentalSensor, reading.sensor_id)
    now = datetime.now(timezone.utc)
    note_body = payload.notes.strip() if payload.notes else "Alert reviewed and field response initiated."
    ack_stamp = f"[ACKNOWLEDGED by {ctx.user.full_name} at {now.strftime('%Y-%m-%d %H:%M UTC')}] {note_body}"
    reading.notes = f"{reading.notes}\n{ack_stamp}".strip() if reading.notes else ack_stamp

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="environmental_alert_acknowledged",
        entity_type="environmental_reading",
        entity_id=str(reading.id),
        new_state={
            "sensor_id": str(reading.sensor_id),
            "sensor_code": sensor.sensor_code if sensor else None,
            "parameter_type": reading.parameter_type,
            "value": reading.value,
            "alert_level": reading.alert_level,
            "notes": note_body,
        },
    )

    recipients = [
        uid
        for uid in find_users_by_roles_and_mine(db, ["mine_manager", "safety_officer"], reading.mine_id)
        if uid != ctx.user.id
    ]
    if recipients:
        await notify_users(
            db,
            user_ids=recipients,
            event_type="environmental_alert_acknowledged",
            priority="medium",
            title=f"Env Alert Acknowledged: {sensor.sensor_code if sensor else reading.parameter_type.upper()}",
            message=f"{ctx.user.full_name} acknowledged {reading.alert_level.upper()} {reading.parameter_type} reading ({reading.value} {reading.unit}): {note_body}",
            entity_type="environmental_sensor",
            entity_id=str(reading.sensor_id),
        )

    db.commit()
    return {
        "id": str(reading.id),
        "sensor_id": str(reading.sensor_id),
        "alert_level": reading.alert_level,
        "acknowledged": True,
        "acknowledged_by": ctx.user.full_name,
        "acknowledged_at": now.isoformat(),
        "notes": reading.notes,
    }


@router.post("/simulate-cycle")
async def generate_simulated_readings(
    inject_breach: bool = Query(default=False),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    ctx: CurrentUserContext = Depends(require_permissions("environmental:ingest")),
    db: Session = Depends(get_db),
):
    """Explicitly labelled development simulator generating synthetic readings until IoT sensors connect."""
    stmt = select(EnvironmentalSensor).where(EnvironmentalSensor.status == "online")
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot simulate telemetry for another mine.",
            )
        stmt = stmt.where(EnvironmentalSensor.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(EnvironmentalSensor.mine_id == mine_id)

    sensors = db.scalars(stmt.order_by(EnvironmentalSensor.sensor_code)).all()

    now = datetime.now(timezone.utc)
    generated = []
    for idx, sensor in enumerate(sensors):
        meta = PARAMETER_DEFAULTS.get(sensor.parameter_type)
        low, high, spike = meta["sim_range"] if meta else (10.0, 20.0, 50.0)
        val = spike if (inject_breach and idx == 0) else round(random.uniform(low, high), 2)
        alert_level = _evaluate_alert_level(db, sensor.parameter_type, sensor.mine_id, val)
        reading = EnvironmentalReading(
            sensor_id=sensor.id,
            mine_id=sensor.mine_id,
            location_id=sensor.location_id,
            parameter_type=sensor.parameter_type,
            value=val,
            unit=sensor.unit,
            alert_level=alert_level,
            is_simulated=True,
            source_protocol="simulator",
            notes="Simulated sensor telemetry cycle (non-IoT development feed)",
            recorded_at=now,
        )
        db.add(reading)
        sensor.last_reading_at = now
        generated.append(
            {
                "sensor_code": sensor.sensor_code,
                "parameter_type": sensor.parameter_type,
                "value": val,
                "unit": sensor.unit,
                "alert_level": alert_level,
                "is_simulated": True,
            }
        )
        if alert_level in {"warning", "critical"}:
            officers = find_users_by_roles_and_mine(
                db, ["environmental_officer", "safety_officer", "mine_manager"], sensor.mine_id
            )
            await notify_users(
                db,
                user_ids=officers,
                event_type="environmental_threshold_violation",
                priority="critical" if alert_level == "critical" else "high",
                title=f"[SIMULATED] {alert_level.upper()} Environmental Alert: {sensor.parameter_type.upper()}",
                message=f"{sensor.name} simulated reading {val} {sensor.unit} exceeded threshold.",
                entity_type="environmental_sensor",
                entity_id=str(sensor.id),
            )

    db.commit()
    return {"simulated": True, "count": len(generated), "readings": generated}
