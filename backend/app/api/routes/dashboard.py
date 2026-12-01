from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import (
    AIDetectionEvent,
    AuditLog,
    ComplianceRecord,
    CorrectiveAction,
    Department,
    EnvironmentalReading,
    EnvironmentalSensor,
    Incident,
    Inspection,
    Notification,
    User,
    Worker,
)

router = APIRouter(prefix="/dashboard", tags=["Governance Dashboard"])


def _filter_demo(rows: list, data_scope: str, attr: str = "is_demo") -> list:
    if data_scope == "operational":
        return [r for r in rows if not bool(getattr(r, attr, False))]
    if data_scope == "demo":
        return [r for r in rows if bool(getattr(r, attr, False))]
    return rows


@router.get("/overview")
def get_dashboard_overview(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    data_scope: str = Query(default="all", pattern="^(all|operational|demo)$"),
    ctx: CurrentUserContext = Depends(require_permissions("dashboard:view")),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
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

    # Incidents
    inc_base = select(Incident)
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

    # Pending Corrective Actions
    ca_stmt = select(CorrectiveAction)
    if "site_supervisor" in ctx.role_codes and len(ctx.role_codes) == 1:
        ca_stmt = ca_stmt.where(CorrectiveAction.assigned_to == ctx.user.id)
    elif ctx.is_worker_only:
        ca_stmt = ca_stmt.where(CorrectiveAction.assigned_to == ctx.user.id)
    elif mine_filter:
        ca_stmt = ca_stmt.where(CorrectiveAction.mine_id == mine_filter)

    unfiltered_cas = db.scalars(ca_stmt).all()
    ca_rows = _filter_demo(unfiltered_cas, data_scope, "is_demo")
    pending_corrective_actions = sum(1 for c in ca_rows if c.status not in {"verified", "closed"})
    overdue_corrective_actions = sum(
        1
        for c in ca_rows
        if c.status not in {"verified", "closed"}
        and (c.due_date.replace(tzinfo=timezone.utc) if c.due_date.tzinfo is None else c.due_date) < now
    )

    # Compliance Percentage
    comp_stmt = select(ComplianceRecord)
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
    insp_stmt = select(Inspection)
    if mine_filter:
        insp_stmt = insp_stmt.where(Inspection.mine_id == mine_filter)
    unfiltered_insp = db.scalars(insp_stmt).all()
    insp_rows = _filter_demo(unfiltered_insp, data_scope, "is_demo")
    upcoming_inspections = sum(1 for i in insp_rows if i.status in {"scheduled", "in_progress"})

    # Environmental Status (only expose sensor telemetry to roles with environmental:view)
    env_alerts_count = 0
    latest_readings = []
    any_simulated = False
    if ctx.has_permission("environmental:view"):
        sensor_stmt = select(EnvironmentalSensor)
        if mine_filter:
            sensor_stmt = sensor_stmt.where(EnvironmentalSensor.mine_id == mine_filter)
        sensors = db.scalars(sensor_stmt).all()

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
                        "sensor_code": sensor.sensor_code,
                        "parameter_type": sensor.parameter_type,
                        "value": latest.value,
                        "unit": latest.unit,
                        "alert_level": latest.alert_level,
                        "is_simulated": latest.is_simulated,
                        "recorded_at": latest.recorded_at.isoformat(),
                    }
                )

    if any(r["alert_level"] == "critical" for r in latest_readings):
        environmental_status = "critical"
    elif any(r["alert_level"] == "warning" for r in latest_readings):
        environmental_status = "warning"
    else:
        environmental_status = "normal"

    # AI Pending Review count
    ai_stmt = select(func.count(AIDetectionEvent.id)).where(
        AIDetectionEvent.review_status == "pending_review"
    )
    if mine_filter:
        ai_stmt = ai_stmt.where(AIDetectionEvent.mine_id == mine_filter)
    if data_scope == "operational":
        ai_stmt = ai_stmt.where(AIDetectionEvent.is_demo.is_(False))
    elif data_scope == "demo":
        ai_stmt = ai_stmt.where(AIDetectionEvent.is_demo.is_(True))
    ai_pending_reviews = db.scalar(ai_stmt) or 0

    # Real vs Demo data separation breakdown (always computed within authorized mine scope)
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
            rep = inc.reported_at.replace(tzinfo=timezone.utc) if inc.reported_at.tzinfo is None else inc.reported_at
            if day_start <= rep < day_end:
                reported_cnt += 1
            if inc.resolved_at:
                res = inc.resolved_at.replace(tzinfo=timezone.utc) if inc.resolved_at.tzinfo is None else inc.resolved_at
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
    depts = db.scalars(dept_stmt).all()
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

    # Priority alerts (unread notifications for current user)
    notifs = db.scalars(
        select(Notification)
        .where(Notification.user_id == ctx.user.id)
        .order_by(Notification.created_at.desc())
        .limit(6)
    ).all()

    # Recent activities (audit logs for permitted roles, scoped by mine)
    recent_activities = []
    if ctx.has_permission("audit:view"):
        audit_stmt = select(AuditLog)
        if not ctx.is_super_admin and ctx.user.mine_id is not None:
            audit_stmt = audit_stmt.where(AuditLog.actor.has(User.mine_id == ctx.user.mine_id))
        elif ctx.is_super_admin and mine_filter is not None:
            audit_stmt = audit_stmt.where(AuditLog.actor.has(User.mine_id == mine_filter))
        audits = db.scalars(audit_stmt.order_by(AuditLog.created_at.desc()).limit(8)).all()
        recent_activities = [
            {
                "id": str(a.id),
                "action": a.action,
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
                "entity_type": "incident",
                "entity_id": i.incident_number,
                "created_at": i.reported_at.isoformat(),
            }
            for i in all_incidents[:6]
        ]

    return {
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
                "is_demo": i.is_demo,
                "reported_at": i.reported_at.isoformat(),
            }
            for i in all_incidents[:6]
        ],
        "environmental_snapshot": latest_readings,
        "priority_alerts": [
            {
                "id": str(n.id),
                "title": n.title,
                "message": n.message,
                "priority": n.priority,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ],
        "recent_activities": recent_activities,
    }
