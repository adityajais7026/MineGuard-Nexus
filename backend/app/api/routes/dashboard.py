from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import (
    AIDetectionEvent,
    AuditLog,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    Department,
    EnvironmentalReading,
    EnvironmentalSensor,
    Incident,
    Inspection,
    InspectionFinding,
    Mine,
    MineLocation,
    Notification,
    Role,
    User,
    UserRole,
    Worker,
)

router = APIRouter(prefix="/dashboard", tags=["Governance Dashboard"])

ROLE_PRIORITY = (
    "super_admin",
    "mine_manager",
    "safety_officer",
    "environmental_officer",
    "compliance_officer",
    "site_supervisor",
    "worker",
)


def _resolve_primary_role(role_codes: set[str]) -> str:
    for r in ROLE_PRIORITY:
        if r in role_codes:
            return r
    return sorted(role_codes)[0] if role_codes else "worker"


def _filter_demo(rows: list, data_scope: str, attr: str = "is_demo") -> list:
    if data_scope == "operational":
        return [r for r in rows if not bool(getattr(r, attr, False))]
    if data_scope == "demo":
        return [r for r in rows if bool(getattr(r, attr, False))]
    return rows


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


@router.get("/overview")
def get_dashboard_overview(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    data_scope: str = Query(default="all", pattern="^(all|operational|demo)$"),
    ctx: CurrentUserContext = Depends(require_permissions("dashboard:view")),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    today = date.today()
    primary_role = _resolve_primary_role(ctx.role_codes)

    if not ctx.is_super_admin:
        if mine_id and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-mine dashboard access is prohibited.",
            )
        mine_filter = ctx.user.mine_id
    else:
        mine_filter = mine_id

    # Workers count (workers only see personal count = 1 if profile exists)
    if ctx.is_worker_only:
        w_stmt = select(func.count(Worker.id)).where(Worker.user_id == ctx.user.id)
    else:
        w_stmt = select(func.count(Worker.id)).where(Worker.status == "active")
        if mine_filter:
            w_stmt = w_stmt.where(Worker.mine_id == mine_filter)
    if data_scope == "operational":
        w_stmt = w_stmt.where(Worker.is_demo.is_(False))
    elif data_scope == "demo":
        w_stmt = w_stmt.where(Worker.is_demo.is_(True))
    total_workers = db.scalar(w_stmt) or 0

    # Incidents (strictly scoped by role and mine)
    inc_base = select(Incident).options(
        selectinload(Incident.mine),
        selectinload(Incident.department),
        selectinload(Incident.location),
        selectinload(Incident.reporter),
        selectinload(Incident.assignee),
    )
    if ctx.is_worker_only:
        inc_base = inc_base.where(Incident.reported_by == ctx.user.id)
    elif mine_filter:
        inc_base = inc_base.where(Incident.mine_id == mine_filter)

    unfiltered_incidents = db.scalars(inc_base.order_by(Incident.reported_at.desc())).all()
    all_incidents = _filter_demo(unfiltered_incidents, data_scope, "is_demo")
    active_incidents = sum(1 for i in all_incidents if i.status not in {"resolved", "closed"})
    resolved_incidents = sum(1 for i in all_incidents if i.status in {"resolved", "closed"})
    critical_alerts = sum(
        1 for i in all_incidents if i.severity == "critical" and i.status not in {"resolved", "closed"}
    )

    # Corrective Actions (scoped by role and mine)
    ca_stmt = select(CorrectiveAction).options(
        selectinload(CorrectiveAction.assignee),
        selectinload(CorrectiveAction.department),
        selectinload(CorrectiveAction.mine),
    )
    if "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1:
        ca_stmt = ca_stmt.where(CorrectiveAction.assigned_to == ctx.user.id)
    elif ctx.is_worker_only:
        ca_stmt = ca_stmt.where(CorrectiveAction.assigned_to == ctx.user.id)
    elif mine_filter:
        ca_stmt = ca_stmt.where(CorrectiveAction.mine_id == mine_filter)

    unfiltered_cas = db.scalars(ca_stmt.order_by(CorrectiveAction.due_date.asc())).all()
    ca_rows = _filter_demo(unfiltered_cas, data_scope, "is_demo")
    pending_corrective_actions = sum(1 for c in ca_rows if c.status not in {"verified", "closed"})
    overdue_corrective_actions = sum(
        1 for c in ca_rows if c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now
    )

    # Compliance Percentage
    comp_stmt = select(ComplianceRecord).options(
        selectinload(ComplianceRecord.requirement),
        selectinload(ComplianceRecord.department),
        selectinload(ComplianceRecord.mine),
    )
    if mine_filter:
        comp_stmt = comp_stmt.where(ComplianceRecord.mine_id == mine_filter)
    unfiltered_comp = db.scalars(comp_stmt).all()
    comp_rows = _filter_demo(unfiltered_comp, data_scope, "is_demo")
    if comp_rows:
        compliant_count = sum(1 for r in comp_rows if r.status == "compliant")
        compliance_percentage = round((compliant_count / len(comp_rows)) * 100, 1)
    else:
        compliance_percentage = 0.0

    # Upcoming Inspections
    insp_stmt = select(Inspection).options(
        selectinload(Inspection.location),
        selectinload(Inspection.inspector),
        selectinload(Inspection.findings),
    )
    if mine_filter:
        insp_stmt = insp_stmt.where(Inspection.mine_id == mine_filter)
    unfiltered_insp = db.scalars(insp_stmt.order_by(Inspection.scheduled_at.desc())).all()
    insp_rows = _filter_demo(unfiltered_insp, data_scope, "is_demo")
    upcoming_inspections = sum(1 for i in insp_rows if i.status in {"scheduled", "in_progress"})

    # Environmental Status (STRICTLY gated by environmental:view)
    env_alerts_count = 0
    latest_readings: list[dict[str, Any]] = []
    sensor_details: list[dict[str, Any]] = []
    any_simulated = False
    if ctx.has_permission("environmental:view"):
        sensor_stmt = select(EnvironmentalSensor).options(
            selectinload(EnvironmentalSensor.location),
            selectinload(EnvironmentalSensor.mine),
        )
        if mine_filter:
            sensor_stmt = sensor_stmt.where(EnvironmentalSensor.mine_id == mine_filter)
        sensors = db.scalars(sensor_stmt.order_by(EnvironmentalSensor.sensor_code)).all()

        for sensor in sensors:
            r_stmt = select(EnvironmentalReading).where(EnvironmentalReading.sensor_id == sensor.id)
            if data_scope == "operational":
                r_stmt = r_stmt.where(EnvironmentalReading.is_simulated.is_(False))
            elif data_scope == "demo":
                r_stmt = r_stmt.where(EnvironmentalReading.is_simulated.is_(True))
            latest = db.scalar(r_stmt.order_by(EnvironmentalReading.recorded_at.desc()).limit(1))
            if latest:
                if latest.is_simulated:
                    any_simulated = True
                if latest.alert_level in {"warning", "critical"}:
                    env_alerts_count += 1
                latest_readings.append(
                    {
                        "sensor_id": str(sensor.id),
                        "reading_id": str(latest.id),
                        "sensor_code": sensor.sensor_code,
                        "sensor_name": sensor.name,
                        "location_name": sensor.location.name if sensor.location else None,
                        "parameter_type": sensor.parameter_type,
                        "value": latest.value,
                        "unit": latest.unit,
                        "alert_level": latest.alert_level,
                        "is_simulated": latest.is_simulated,
                        "acknowledged": bool(latest.notes and "[ACKNOWLEDGED" in latest.notes),
                        "recorded_at": latest.recorded_at.isoformat(),
                    }
                )
            sensor_details.append(
                {
                    "id": str(sensor.id),
                    "sensor_code": sensor.sensor_code,
                    "name": sensor.name,
                    "mine_id": str(sensor.mine_id),
                    "mine_name": sensor.mine.name if sensor.mine else None,
                    "location_name": sensor.location.name if sensor.location else None,
                    "parameter_type": sensor.parameter_type,
                    "unit": sensor.unit,
                    "status": sensor.status,
                    "data_source": sensor.data_source,
                    "latest_reading_id": str(latest.id) if latest else None,
                    "latest_value": latest.value if latest else None,
                    "latest_alert_level": latest.alert_level if latest else "normal",
                    "latest_acknowledged": bool(latest and latest.notes and "[ACKNOWLEDGED" in latest.notes),
                    "is_simulated": latest.is_simulated if latest else (sensor.data_source == "simulated"),
                    "recorded_at": latest.recorded_at.isoformat() if latest else None,
                }
            )

    if any(r["alert_level"] == "critical" for r in latest_readings):
        environmental_status = "critical"
    elif any(r["alert_level"] == "warning" for r in latest_readings):
        environmental_status = "warning"
    else:
        environmental_status = "normal"

    # AI Detection Events (only queried for KPIs and authorized roles)
    ai_base = select(AIDetectionEvent).options(
        selectinload(AIDetectionEvent.location),
        selectinload(AIDetectionEvent.mine),
    )
    if mine_filter:
        ai_base = ai_base.where(AIDetectionEvent.mine_id == mine_filter)
    unfiltered_ai = db.scalars(ai_base.order_by(AIDetectionEvent.detected_at.desc())).all()
    ai_rows = _filter_demo(unfiltered_ai, data_scope, "is_demo")
    ai_pending_reviews = sum(1 for e in ai_rows if e.review_status == "pending_review")

    # Real vs Demo data separation breakdown
    data_breakdown = {
        "operational_incidents": sum(1 for i in unfiltered_incidents if not i.is_demo),
        "demo_incidents": sum(1 for i in unfiltered_incidents if i.is_demo),
        "operational_actions": sum(1 for a in unfiltered_cas if not a.is_demo),
        "demo_actions": sum(1 for a in unfiltered_cas if a.is_demo),
        "operational_compliance": sum(1 for c in unfiltered_comp if not c.is_demo),
        "demo_compliance": sum(1 for c in unfiltered_comp if c.is_demo),
        "operational_inspections": sum(1 for i in unfiltered_insp if not i.is_demo),
        "demo_inspections": sum(1 for i in unfiltered_insp if i.is_demo),
    }
    data_breakdown["has_demo_data"] = any(
        [
            data_breakdown["demo_incidents"] > 0,
            data_breakdown["demo_actions"] > 0,
            data_breakdown["demo_compliance"] > 0,
            data_breakdown["demo_inspections"] > 0,
            any_simulated,
        ]
    )

    # Safety performance trend (last 7 days incidents vs resolved)
    trends = []
    for day_offset in range(6, -1, -1):
        day_start = (now - timedelta(days=day_offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        reported_cnt = 0
        resolved_cnt = 0
        for inc in all_incidents:
            rep = _as_utc(inc.reported_at)
            if day_start <= rep < day_end:
                reported_cnt += 1
            if inc.resolved_at:
                res = _as_utc(inc.resolved_at)
                if day_start <= res < day_end:
                    resolved_cnt += 1
        trends.append(
            {
                "date": day_start.strftime("%d %b"),
                "reported": reported_cnt,
                "resolved": resolved_cnt,
            }
        )

    # Department-wise performance
    dept_stmt = select(Department)
    if mine_filter:
        dept_stmt = dept_stmt.where(Department.mine_id == mine_filter)
    depts = db.scalars(dept_stmt.order_by(Department.name)).all()
    department_performance = []
    if not ctx.is_worker_only:
        for d in depts:
            dept_inc = [i for i in all_incidents if i.department_id == d.id]
            dept_ca = [c for c in ca_rows if c.department_id == d.id]
            dept_comp = [r for r in comp_rows if r.department_id == d.id]
            comp_pct = (
                round((sum(1 for r in dept_comp if r.status == "compliant") / len(dept_comp)) * 100, 1)
                if dept_comp
                else 100.0
            )
            department_performance.append(
                {
                    "department": d.name,
                    "code": d.code,
                    "open_incidents": sum(1 for i in dept_inc if i.status not in {"resolved", "closed"}),
                    "resolved_incidents": sum(1 for i in dept_inc if i.status in {"resolved", "closed"}),
                    "pending_actions": sum(1 for c in dept_ca if c.status not in {"verified", "closed"}),
                    "compliance_pct": comp_pct,
                }
            )

    # Priority alerts (notifications for current user)
    notifs = db.scalars(
        select(Notification)
        .where(Notification.user_id == ctx.user.id)
        .order_by(Notification.created_at.desc())
        .limit(8)
    ).all()

    # Recent activities (audit logs for permitted roles, scoped by mine)
    recent_activities = []
    if ctx.has_permission("audit:view"):
        audit_stmt = select(AuditLog).options(selectinload(AuditLog.actor))
        if not ctx.is_super_admin and ctx.user.mine_id is not None:
            audit_stmt = audit_stmt.where(AuditLog.actor.has(User.mine_id == ctx.user.mine_id))
        elif ctx.is_super_admin and mine_filter is not None:
            audit_stmt = audit_stmt.where(AuditLog.actor.has(User.mine_id == mine_filter))
        audits = db.scalars(audit_stmt.order_by(AuditLog.created_at.desc()).limit(10)).all()
        recent_activities = [
            {
                "id": str(a.id),
                "action": a.action,
                "actor_name": a.actor.full_name if a.actor else "System",
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "created_at": a.created_at.isoformat(),
            }
            for a in audits
        ]
    else:
        recent_activities = [
            {
                "id": str(i.id),
                "action": f"incident_{i.status}",
                "actor_name": i.reporter.full_name if i.reporter else "System",
                "entity_type": "incident",
                "entity_id": i.incident_number,
                "created_at": i.reported_at.isoformat(),
            }
            for i in all_incidents[:6]
        ]

    # Build role-specific real database summary block
    role_summary: dict[str, Any] = _build_role_summary(
        db=db,
        ctx=ctx,
        primary_role=primary_role,
        mine_filter=mine_filter,
        data_scope=data_scope,
        now=now,
        today=today,
        all_incidents=all_incidents,
        ca_rows=ca_rows,
        comp_rows=comp_rows,
        insp_rows=insp_rows,
        ai_rows=ai_rows,
        sensor_details=sensor_details,
        depts=depts,
        total_workers=total_workers,
        environmental_status=environmental_status,
    )

    return {
        "primary_role": primary_role,
        "kpis": {
            "total_workers": total_workers,
            "active_incidents": active_incidents,
            "critical_alerts": critical_alerts,
            "pending_corrective_actions": pending_corrective_actions,
            "overdue_corrective_actions": overdue_corrective_actions,
            "resolved_incidents": resolved_incidents,
            "compliance_percentage": compliance_percentage,
            "upcoming_inspections": upcoming_inspections,
            "environmental_status": environmental_status,
            "environmental_alerts": env_alerts_count,
            "environmental_is_simulated": any_simulated,
            "ai_pending_reviews": ai_pending_reviews,
        },
        "role_summary": role_summary,
        "data_breakdown": data_breakdown,
        "applied_filters": {
            "mine_id": str(mine_filter) if mine_filter else None,
            "data_scope": data_scope,
        },
        "safety_trends": trends,
        "department_performance": department_performance,
        "recent_incidents": [
            {
                "id": str(i.id),
                "incident_number": i.incident_number,
                "title": i.title,
                "category": i.category,
                "severity": i.severity,
                "status": i.status,
                "mine_name": i.mine.name if i.mine else None,
                "location_name": i.location.name if i.location else None,
                "is_demo": i.is_demo,
                "reported_at": i.reported_at.isoformat(),
            }
            for i in all_incidents[:8]
        ],
        "environmental_snapshot": latest_readings,
        "priority_alerts": [
            {
                "id": str(n.id),
                "title": n.title,
                "message": n.message,
                "event_type": n.event_type,
                "priority": n.priority,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ],
        "recent_activities": recent_activities,
    }


def _compliance_status_counts(comp_rows: list[ComplianceRecord]) -> dict[str, int]:
    counts = {
        "compliant": 0,
        "pending_evidence": 0,
        "under_review": 0,
        "non_compliant": 0,
        "expired": 0,
    }
    for r in comp_rows:
        if r.status in counts:
            counts[r.status] += 1
    return counts


def _build_role_summary(
    *,
    db: Session,
    ctx: CurrentUserContext,
    primary_role: str,
    mine_filter: Optional[uuid.UUID],
    data_scope: str,
    now: datetime,
    today: date,
    all_incidents: list[Incident],
    ca_rows: list[CorrectiveAction],
    comp_rows: list[ComplianceRecord],
    insp_rows: list[Inspection],
    ai_rows: list[AIDetectionEvent],
    sensor_details: list[dict[str, Any]],
    depts: list[Department],
    total_workers: int,
    environmental_status: str,
) -> dict[str, Any]:
    if primary_role == "super_admin":
        mines_stmt = select(Mine).order_by(Mine.code)
        if mine_filter:
            mines_stmt = mines_stmt.where(Mine.id == mine_filter)
        mines = _filter_demo(db.scalars(mines_stmt).all(), data_scope, "is_demo")
        mine_ids = [m.id for m in mines]

        all_locs = (
            db.scalars(select(MineLocation).where(MineLocation.mine_id.in_(mine_ids))).all()
            if mine_ids
            else []
        )
        all_users = db.scalars(select(User).options(selectinload(User.roles))).all()
        users_by_role: dict[str, int] = defaultdict(int)
        for u in all_users:
            for r in u.roles:
                users_by_role[r.code] += 1

        workers_all = (
            _filter_demo(
                db.scalars(select(Worker).where(Worker.mine_id.in_(mine_ids), Worker.status == "active")).all(),
                data_scope,
                "is_demo",
            )
            if mine_ids
            else []
        )

        mines_overview = []
        for m in mines:
            m_depts = [d for d in depts if d.mine_id == m.id]
            m_locs = [loc for loc in all_locs if loc.mine_id == m.id]
            m_workers = [w for w in workers_all if w.mine_id == m.id]
            m_incs = [i for i in all_incidents if i.mine_id == m.id]
            m_comps = [c for c in comp_rows if c.mine_id == m.id]
            m_cas = [c for c in ca_rows if c.mine_id == m.id]
            m_sensors = [s for s in sensor_details if s["mine_id"] == str(m.id)]
            m_comp_pct = (
                round((sum(1 for c in m_comps if c.status == "compliant") / len(m_comps)) * 100, 1)
                if m_comps
                else 0.0
            )
            mines_overview.append(
                {
                    "id": str(m.id),
                    "code": m.code,
                    "name": m.name,
                    "mine_type": m.mine_type,
                    "state": m.state,
                    "district": m.district,
                    "is_demo": m.is_demo,
                    "departments": len(m_depts),
                    "locations": len(m_locs),
                    "workers": len(m_workers),
                    "open_incidents": sum(1 for i in m_incs if i.status not in {"resolved", "closed"}),
                    "critical_incidents": sum(
                        1 for i in m_incs if i.severity == "critical" and i.status not in {"resolved", "closed"}
                    ),
                    "compliance_pct": m_comp_pct,
                    "env_alerts": sum(1 for s in m_sensors if s["latest_alert_level"] in {"warning", "critical"}),
                    "overdue_actions": sum(
                        1 for c in m_cas if c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now
                    ),
                }
            )

        return {
            "role": "super_admin",
            "total_mines": len(mines),
            "active_mines": sum(1 for m in mines if m.status == "active"),
            "total_departments": len(depts),
            "total_locations": len(all_locs),
            "total_users": len(all_users),
            "active_users": sum(1 for u in all_users if u.status == "active"),
            "inactive_users": sum(1 for u in all_users if u.status != "active"),
            "users_by_role": dict(users_by_role),
            "total_incidents": len(all_incidents),
            "open_incidents": sum(1 for i in all_incidents if i.status not in {"resolved", "closed"}),
            "critical_incidents": sum(
                1 for i in all_incidents if i.severity == "critical" and i.status not in {"resolved", "closed"}
            ),
            "resolved_incidents": sum(1 for i in all_incidents if i.status in {"resolved", "closed"}),
            "active_ai_alerts": sum(1 for e in ai_rows if e.violation_flag and e.review_status == "pending_review"),
            "simulated_ai_alerts": sum(1 for e in ai_rows if e.source_type == "demo_simulation"),
            "uploaded_ai_alerts": sum(1 for e in ai_rows if e.source_type != "demo_simulation"),
            "environmental_violations": sum(
                1 for s in sensor_details if s["latest_alert_level"] in {"warning", "critical"}
            ),
            "offline_sensors": sum(1 for s in sensor_details if s["status"] == "offline"),
            "compliance_summary": _compliance_status_counts(comp_rows),
            "pending_inspections": sum(1 for i in insp_rows if i.status in {"scheduled", "in_progress"}),
            "overdue_corrective_actions": sum(
                1 for c in ca_rows if c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now
            ),
            "mines_overview": mines_overview,
        }

    if primary_role == "mine_manager":
        mine_obj = db.get(Mine, mine_filter) if mine_filter else None
        loc_count = (
            db.scalar(select(func.count(MineLocation.id)).where(MineLocation.mine_id == mine_filter))
            if mine_filter
            else 0
        ) or 0
        ca_total = len(ca_rows)
        ca_completed = sum(1 for c in ca_rows if c.status in {"verified", "closed"})
        ca_rate = round((ca_completed / ca_total) * 100, 1) if ca_total else 0.0
        pending_verifs = [c for c in ca_rows if c.status == "evidence_submitted"]
        overdue_list = [
            c for c in ca_rows if c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now
        ]
        high_risks = [
            i for i in all_incidents if i.severity in {"critical", "high"} and i.status not in {"resolved", "closed"}
        ]
        return {
            "role": "mine_manager",
            "mine": (
                {
                    "id": str(mine_obj.id),
                    "code": mine_obj.code,
                    "name": mine_obj.name,
                    "mine_type": mine_obj.mine_type,
                    "state": mine_obj.state,
                    "district": mine_obj.district,
                    "license_number": mine_obj.license_number,
                    "is_demo": mine_obj.is_demo,
                }
                if mine_obj
                else None
            ),
            "total_departments": len(depts),
            "total_locations": loc_count,
            "ca_total": ca_total,
            "ca_completed": ca_completed,
            "ca_completion_rate_pct": ca_rate,
            "pending_verifications_count": len(pending_verifs),
            "pending_verifications": [
                {
                    "id": str(c.id),
                    "action_code": c.action_code,
                    "title": c.title,
                    "priority": c.priority,
                    "assignee_name": c.assignee.full_name if c.assignee else None,
                    "due_date": c.due_date.isoformat(),
                }
                for c in pending_verifs[:6]
            ],
            "overdue_actions": [
                {
                    "id": str(c.id),
                    "action_code": c.action_code,
                    "title": c.title,
                    "priority": c.priority,
                    "status": c.status,
                    "assignee_name": c.assignee.full_name if c.assignee else None,
                    "due_date": c.due_date.isoformat(),
                }
                for c in overdue_list[:6]
            ],
            "compliance_breakdown": _compliance_status_counts(comp_rows),
            "inspection_summary": {
                "total": len(insp_rows),
                "scheduled": sum(1 for i in insp_rows if i.status == "scheduled"),
                "in_progress": sum(1 for i in insp_rows if i.status == "in_progress"),
                "completed": sum(1 for i in insp_rows if i.status == "completed"),
                "violations_found": sum(
                    1 for i in insp_rows if i.overall_result in {"violations_found", "critical_halt"}
                ),
            },
            "high_priority_risks": [
                {
                    "id": str(i.id),
                    "incident_number": i.incident_number,
                    "title": i.title,
                    "category": i.category,
                    "severity": i.severity,
                    "status": i.status,
                    "location_name": i.location.name if i.location else None,
                    "reported_at": i.reported_at.isoformat(),
                }
                for i in high_risks[:6]
            ],
        }

    if primary_role == "safety_officer":
        ppe_cats = {"ppe_violation", "ai_detected_ppe_violation"}
        pending_triage = [i for i in all_incidents if i.status in {"reported", "under_review"}]
        open_inv = [i for i in all_incidents if i.status in {"assigned", "investigation", "action_required"}]
        pending_ca_ver = [c for c in ca_rows if c.status == "evidence_submitted"]
        safety_insps = [
            i
            for i in insp_rows
            if i.category in {"workplace_safety", "ppe_compliance", "equipment_safety"}
        ]
        return {
            "role": "safety_officer",
            "ai_alerts_total": len(ai_rows),
            "ai_alerts_pending": sum(1 for e in ai_rows if e.review_status == "pending_review"),
            "ai_alerts_confirmed": sum(1 for e in ai_rows if e.review_status == "confirmed_violation"),
            "ai_alerts_simulated": sum(1 for e in ai_rows if e.source_type == "demo_simulation"),
            "ai_alerts_uploaded": sum(1 for e in ai_rows if e.source_type != "demo_simulation"),
            "ppe_violation_incidents": sum(1 for i in all_incidents if i.category in ppe_cats),
            "pending_triage_count": len(pending_triage),
            "open_investigations_count": len(open_inv),
            "safety_inspections_upcoming": sum(1 for i in safety_insps if i.status in {"scheduled", "in_progress"}),
            "pending_ca_verifications_count": len(pending_ca_ver),
            "recent_ai_alerts": [
                {
                    "id": str(e.id),
                    "event_code": e.event_code,
                    "source_type": e.source_type,
                    "camera_label": e.camera_label,
                    "location_name": e.location.name if e.location else None,
                    "violation_flag": e.violation_flag,
                    "violation_summary": e.violation_summary,
                    "detected_classes": e.detected_classes,
                    "max_confidence": e.max_confidence,
                    "review_status": e.review_status,
                    "is_demo": e.is_demo,
                    "detected_at": e.detected_at.isoformat(),
                }
                for e in ai_rows[:8]
            ],
            "pending_triage_incidents": [
                {
                    "id": str(i.id),
                    "incident_number": i.incident_number,
                    "title": i.title,
                    "category": i.category,
                    "severity": i.severity,
                    "status": i.status,
                    "reporter_name": i.reporter.full_name if i.reporter else None,
                    "location_name": i.location.name if i.location else None,
                    "reported_at": i.reported_at.isoformat(),
                }
                for i in pending_triage[:6]
            ],
            "pending_ca_verifications": [
                {
                    "id": str(c.id),
                    "action_code": c.action_code,
                    "title": c.title,
                    "priority": c.priority,
                    "assignee_name": c.assignee.full_name if c.assignee else None,
                    "due_date": c.due_date.isoformat(),
                }
                for c in pending_ca_ver[:6]
            ],
        }

    if primary_role == "environmental_officer":
        active_viols = [s for s in sensor_details if s["latest_alert_level"] in {"warning", "critical"}]
        offline_list = [s for s in sensor_details if s["status"] == "offline"]
        env_incs = [
            i
            for i in all_incidents
            if i.category in {"environmental_violation", "gas_exposure"} and i.status not in {"resolved", "closed"}
        ]
        env_cas = [c for c in ca_rows if c.source_type == "environmental" and c.status not in {"verified", "closed"}]
        param_groups: dict[str, list[float]] = defaultdict(list)
        param_units: dict[str, str] = {}
        for s in sensor_details:
            if s["latest_value"] is not None:
                param_groups[s["parameter_type"]].append(float(s["latest_value"]))
                param_units[s["parameter_type"]] = s["unit"]
        parameter_summary = [
            {
                "parameter_type": p,
                "unit": param_units[p],
                "latest_avg": round(sum(vals) / len(vals), 2),
                "sensor_count": len(vals),
            }
            for p, vals in sorted(param_groups.items())
        ]
        return {
            "role": "environmental_officer",
            "total_sensors": len(sensor_details),
            "online_sensors": sum(1 for s in sensor_details if s["status"] == "online"),
            "offline_sensors": len(offline_list),
            "maintenance_sensors": sum(1 for s in sensor_details if s["status"] == "maintenance"),
            "normal_sensors": sum(1 for s in sensor_details if s["latest_alert_level"] == "normal"),
            "warning_sensors": sum(1 for s in sensor_details if s["latest_alert_level"] == "warning"),
            "critical_sensors": sum(1 for s in sensor_details if s["latest_alert_level"] == "critical"),
            "environmental_incidents_open": len(env_incs),
            "environmental_cas_pending": len(env_cas),
            "active_violations": active_viols,
            "offline_sensor_list": offline_list,
            "parameter_summary": parameter_summary,
            "environmental_incidents": [
                {
                    "id": str(i.id),
                    "incident_number": i.incident_number,
                    "title": i.title,
                    "severity": i.severity,
                    "status": i.status,
                    "location_name": i.location.name if i.location else None,
                    "reported_at": i.reported_at.isoformat(),
                }
                for i in env_incs[:6]
            ],
        }

    if primary_role == "compliance_officer":
        total_reqs = db.scalar(select(func.count(ComplianceRequirement.id))) or 0
        status_counts = _compliance_status_counts(comp_rows)
        overdue_deadlines = [
            r
            for r in comp_rows
            if r.status != "compliant"
            and ((r.expiry_date and r.expiry_date < today) or (r.next_review_date and r.next_review_date < today))
        ]
        upcoming_deadlines = [
            r
            for r in comp_rows
            if r.expiry_date and today <= r.expiry_date <= today + timedelta(days=30)
        ]
        violation_findings = sum(
            1 for insp in insp_rows for f in insp.findings if f.is_violation
        )
        comp_cas = [c for c in ca_rows if c.source_type in {"compliance", "inspection"}]
        actionable = [r for r in comp_rows if r.status in {"expired", "non_compliant", "pending_evidence", "under_review"}]
        return {
            "role": "compliance_officer",
            "total_requirements": total_reqs,
            "total_records": len(comp_rows),
            "status_counts": status_counts,
            "overdue_deadlines_count": len(overdue_deadlines),
            "upcoming_deadlines_count": len(upcoming_deadlines),
            "inspections_total": len(insp_rows),
            "inspections_scheduled": sum(1 for i in insp_rows if i.status in {"scheduled", "in_progress"}),
            "inspections_with_violations": sum(
                1 for i in insp_rows if i.overall_result in {"violations_found", "critical_halt"}
            ),
            "total_violation_findings": violation_findings,
            "compliance_cas_open": sum(1 for c in comp_cas if c.status not in {"verified", "closed"}),
            "compliance_cas_awaiting_verification": sum(1 for c in comp_cas if c.status == "evidence_submitted"),
            "actionable_records": [
                {
                    "id": str(r.id),
                    "requirement_code": r.requirement.code if r.requirement else "",
                    "requirement_title": r.requirement.title if r.requirement else "",
                    "regulatory_category": r.requirement.regulatory_category if r.requirement else "",
                    "department_name": r.department.name if r.department else None,
                    "status": r.status,
                    "expiry_date": r.expiry_date.isoformat() if r.expiry_date else None,
                    "next_review_date": r.next_review_date.isoformat() if r.next_review_date else None,
                }
                for r in actionable[:10]
            ],
        }

    if primary_role == "site_supervisor":
        mine_locs = (
            db.scalars(select(MineLocation).where(MineLocation.mine_id == mine_filter).order_by(MineLocation.name)).all()
            if mine_filter
            else []
        )
        assigned_loc = db.get(MineLocation, ctx.user.assigned_location_id) if ctx.user.assigned_location_id else None
        worker_hazards = [i for i in all_incidents if i.status in {"reported", "under_review"}]
        assigned_incs = [
            i for i in all_incidents if i.assigned_to == ctx.user.id and i.status not in {"resolved", "closed"}
        ]
        assigned_insps = [i for i in insp_rows if i.inspector_id == ctx.user.id]
        equip_hazards = [
            i
            for i in all_incidents
            if i.category in {"equipment_malfunction", "electrical_hazard"} and i.status not in {"resolved", "closed"}
        ]
        return {
            "role": "site_supervisor",
            "assigned_location": (
                {
                    "id": str(assigned_loc.id),
                    "code": assigned_loc.code,
                    "name": assigned_loc.name,
                    "zone_type": assigned_loc.zone_type,
                    "risk_classification": assigned_loc.risk_classification,
                }
                if assigned_loc
                else None
            ),
            "mine_locations_count": len(mine_locs),
            "active_workforce_count": total_workers,
            "worker_hazards_awaiting_review_count": len(worker_hazards),
            "assigned_incidents_count": len(assigned_incs),
            "equipment_hazards_open": len(equip_hazards),
            "assigned_inspections_pending": sum(1 for i in assigned_insps if i.status in {"scheduled", "in_progress"}),
            "worker_hazards_awaiting_review": [
                {
                    "id": str(i.id),
                    "incident_number": i.incident_number,
                    "title": i.title,
                    "category": i.category,
                    "severity": i.severity,
                    "status": i.status,
                    "reporter_name": i.reporter.full_name if i.reporter else None,
                    "location_name": i.location.name if i.location else None,
                    "reported_at": i.reported_at.isoformat(),
                }
                for i in worker_hazards[:6]
            ],
            "assigned_inspections": [
                {
                    "id": str(i.id),
                    "inspection_code": i.inspection_code,
                    "title": i.title,
                    "category": i.category,
                    "status": i.status,
                    "location_name": i.location.name if i.location else None,
                    "scheduled_at": i.scheduled_at.isoformat(),
                }
                for i in assigned_insps[:6]
            ],
            "assigned_actions": [
                {
                    "id": str(c.id),
                    "action_code": c.action_code,
                    "title": c.title,
                    "priority": c.priority,
                    "status": c.status,
                    "due_date": c.due_date.isoformat(),
                    "is_overdue": c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now,
                }
                for c in ca_rows[:8]
            ],
        }

    # Worker role summary — strictly personal profile, personal hazard reports, personally assigned tasks
    worker_profile = db.scalar(
        select(Worker)
        .options(
            selectinload(Worker.mine),
            selectinload(Worker.department),
            selectinload(Worker.location),
        )
        .where(Worker.user_id == ctx.user.id)
    )
    supervisor_name = None
    if ctx.user.mine_id:
        sup_user = db.scalar(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.code == "site_supervisor", User.mine_id == ctx.user.mine_id, User.status == "active")
            .limit(1)
        )
        if sup_user:
            supervisor_name = sup_user.full_name

    return {
        "role": "worker",
        "profile": {
            "employee_id": worker_profile.employee_id if worker_profile else (ctx.user.employee_code or "N/A"),
            "full_name": worker_profile.full_name if worker_profile else ctx.user.full_name,
            "designation": worker_profile.designation if worker_profile else "Mine Worker",
            "shift": worker_profile.shift if worker_profile else "day",
            "mine_name": (
                worker_profile.mine.name
                if worker_profile and worker_profile.mine
                else (ctx.user.mine.name if ctx.user.mine else None)
            ),
            "department_name": (
                worker_profile.department.name
                if worker_profile and worker_profile.department
                else (ctx.user.department.name if ctx.user.department else None)
            ),
            "location_name": (
                worker_profile.location.name
                if worker_profile and worker_profile.location
                else (ctx.user.assigned_location.name if ctx.user.assigned_location else None)
            ),
            "supervisor_name": supervisor_name,
            "safety_training_valid_until": (
                worker_profile.safety_training_valid_until.isoformat()
                if worker_profile and worker_profile.safety_training_valid_until
                else None
            ),
            "medical_fitness_status": worker_profile.medical_fitness_status if worker_profile else "fit",
            "status": worker_profile.status if worker_profile else ctx.user.status,
        },
        "my_incidents_total": len(all_incidents),
        "my_incidents_open": sum(1 for i in all_incidents if i.status not in {"resolved", "closed"}),
        "my_incidents_resolved": sum(1 for i in all_incidents if i.status in {"resolved", "closed"}),
        "my_recent_reports": [
            {
                "id": str(i.id),
                "incident_number": i.incident_number,
                "title": i.title,
                "category": i.category,
                "severity": i.severity,
                "status": i.status,
                "location_name": i.location.name if i.location else None,
                "reported_at": i.reported_at.isoformat(),
            }
            for i in all_incidents[:8]
        ],
        "my_assigned_tasks": [
            {
                "id": str(c.id),
                "action_code": c.action_code,
                "title": c.title,
                "priority": c.priority,
                "status": c.status,
                "due_date": c.due_date.isoformat(),
                "is_overdue": c.status not in {"verified", "closed"} and _as_utc(c.due_date) < now,
            }
            for c in ca_rows[:8]
        ],
        "safety_instructions": [
            "Wear certified safety helmet, reflective high-visibility vest, steel-toe boots, and functional cap-lamp before entering active mine zones.",
            "Verify personal gas detector calibration before shift entry; evacuate immediately if CH4 exceeds 1.25% or CO alarm sounds.",
            "Report loose roof strata, damaged conveyor guards, electrical insulation wear, or blocked emergency paths immediately via Report Hazard.",
            f"Current mine environmental status: {environmental_status.upper()} — follow Site Supervisor shift advisories.",
        ],
    }
