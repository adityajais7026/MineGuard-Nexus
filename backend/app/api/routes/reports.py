from collections import Counter
import csv
from datetime import date, datetime, timedelta, timezone
import io
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import (
    AIDetectionEvent,
    ComplianceRecord,
    CorrectiveAction,
    EnvironmentalReading,
    Incident,
    Inspection,
    Mine,
)

router = APIRouter(prefix="/reports", tags=["Analytics & Reporting"])

DATA_SCOPE_LABELS = {
    "all": "All Records (Operational + Demo)",
    "operational": "Operational Records Only",
    "demo": "Demonstration Records Only",
}


def _resolve_mine_scope(ctx: CurrentUserContext, mine_id: Optional[uuid.UUID]) -> Optional[uuid.UUID]:
    if not ctx.is_super_admin:
        if mine_id and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-mine analytics and report export access is prohibited.",
            )
        return ctx.user.mine_id
    return mine_id


def _resolve_date_bounds(
    date_from: Optional[date],
    date_to: Optional[date],
) -> tuple[Optional[datetime], Optional[datetime]]:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to.",
        )
    start_dt = (
        datetime(date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc)
        if date_from
        else None
    )
    end_dt = (
        datetime(date_to.year, date_to.month, date_to.day, tzinfo=timezone.utc) + timedelta(days=1)
        if date_to
        else None
    )
    return start_dt, end_dt


def _filter_demo_rows(rows: list, data_scope: str, attr: str = "is_demo") -> list:
    if data_scope == "operational":
        return [r for r in rows if not bool(getattr(r, attr, False))]
    if data_scope == "demo":
        return [r for r in rows if bool(getattr(r, attr, False))]
    return rows


def _safe_csv_cell(value) -> object:
    if isinstance(value, str) and value[:1] in ("=", "+", "@", "\t", "\r"):
        return f"'{value}"
    return value


def _latin1_safe(text: str, max_len: int) -> str:
    return (text or "").encode("latin-1", "replace").decode("latin-1")[:max_len]


@router.get("/analytics")
def get_analytics_summary(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    data_scope: str = Query(default="all", pattern="^(all|operational|demo)$"),
    ctx: CurrentUserContext = Depends(require_permissions("reports:view")),
    db: Session = Depends(get_db),
):
    mine_filter = _resolve_mine_scope(ctx, mine_id)
    start_dt, end_dt = _resolve_date_bounds(date_from, date_to)
    now = datetime.now(timezone.utc)

    inc_stmt = select(Incident)
    ca_stmt = select(CorrectiveAction)
    comp_stmt = select(ComplianceRecord).options(selectinload(ComplianceRecord.requirement))
    insp_stmt = select(Inspection)
    ai_stmt = select(AIDetectionEvent)
    env_stmt = select(EnvironmentalReading)

    if mine_filter:
        inc_stmt = inc_stmt.where(Incident.mine_id == mine_filter)
        ca_stmt = ca_stmt.where(CorrectiveAction.mine_id == mine_filter)
        comp_stmt = comp_stmt.where(ComplianceRecord.mine_id == mine_filter)
        insp_stmt = insp_stmt.where(Inspection.mine_id == mine_filter)
        ai_stmt = ai_stmt.where(AIDetectionEvent.mine_id == mine_filter)
        env_stmt = env_stmt.where(EnvironmentalReading.mine_id == mine_filter)

    if start_dt:
        inc_stmt = inc_stmt.where(Incident.reported_at >= start_dt)
        ca_stmt = ca_stmt.where(CorrectiveAction.created_at >= start_dt)
        comp_stmt = comp_stmt.where(ComplianceRecord.created_at >= start_dt)
        insp_stmt = insp_stmt.where(Inspection.scheduled_at >= start_dt)
        ai_stmt = ai_stmt.where(AIDetectionEvent.detected_at >= start_dt)
        env_stmt = env_stmt.where(EnvironmentalReading.recorded_at >= start_dt)

    if end_dt:
        inc_stmt = inc_stmt.where(Incident.reported_at < end_dt)
        ca_stmt = ca_stmt.where(CorrectiveAction.created_at < end_dt)
        comp_stmt = comp_stmt.where(ComplianceRecord.created_at < end_dt)
        insp_stmt = insp_stmt.where(Inspection.scheduled_at < end_dt)
        ai_stmt = ai_stmt.where(AIDetectionEvent.detected_at < end_dt)
        env_stmt = env_stmt.where(EnvironmentalReading.recorded_at < end_dt)

    all_incidents = db.scalars(inc_stmt).all()
    all_actions = db.scalars(ca_stmt).all()
    all_compliance = db.scalars(comp_stmt).all()
    all_inspections = db.scalars(insp_stmt).all()
    all_ai_events = db.scalars(ai_stmt).all()
    all_readings = db.scalars(env_stmt.order_by(EnvironmentalReading.recorded_at.desc()).limit(500)).all()

    real_vs_demo = {
        "incidents": {
            "operational": sum(1 for i in all_incidents if not i.is_demo),
            "demo": sum(1 for i in all_incidents if i.is_demo),
        },
        "corrective_actions": {
            "operational": sum(1 for a in all_actions if not a.is_demo),
            "demo": sum(1 for a in all_actions if a.is_demo),
        },
        "compliance_records": {
            "operational": sum(1 for c in all_compliance if not c.is_demo),
            "demo": sum(1 for c in all_compliance if c.is_demo),
        },
        "inspections": {
            "operational": sum(1 for i in all_inspections if not i.is_demo),
            "demo": sum(1 for i in all_inspections if i.is_demo),
        },
        "ai_events": {
            "operational": sum(1 for e in all_ai_events if not e.is_demo),
            "demo": sum(1 for e in all_ai_events if e.is_demo),
        },
        "environmental_readings": {
            "operational": sum(1 for r in all_readings if not r.is_simulated),
            "simulated": sum(1 for r in all_readings if r.is_simulated),
        },
    }

    has_demo_data = any(
        [
            real_vs_demo["incidents"]["demo"] > 0,
            real_vs_demo["corrective_actions"]["demo"] > 0,
            real_vs_demo["compliance_records"]["demo"] > 0,
            real_vs_demo["inspections"]["demo"] > 0,
            real_vs_demo["ai_events"]["demo"] > 0,
            real_vs_demo["environmental_readings"]["simulated"] > 0,
        ]
    )

    incidents = _filter_demo_rows(all_incidents, data_scope, "is_demo")
    actions = _filter_demo_rows(all_actions, data_scope, "is_demo")
    compliance = _filter_demo_rows(all_compliance, data_scope, "is_demo")
    inspections = _filter_demo_rows(all_inspections, data_scope, "is_demo")
    ai_events = _filter_demo_rows(all_ai_events, data_scope, "is_demo")
    readings = _filter_demo_rows(all_readings, data_scope, "is_simulated")

    compliant_count = sum(1 for c in compliance if c.status == "compliant")
    compliance_rate_pct = round((compliant_count / len(compliance)) * 100, 1) if compliance else 0.0
    open_incidents = sum(1 for i in incidents if i.status not in {"resolved", "closed"})
    overdue_actions = sum(
        1
        for a in actions
        if a.status not in {"verified", "closed"}
        and (a.due_date.replace(tzinfo=timezone.utc) if a.due_date.tzinfo is None else a.due_date) < now
    )

    return {
        "incidents_by_category": [
            {"name": k, "count": v} for k, v in Counter(i.category for i in incidents).items()
        ],
        "incidents_by_severity": [
            {"name": k, "count": v} for k, v in Counter(i.severity for i in incidents).items()
        ],
        "incidents_by_status": [
            {"name": k, "count": v} for k, v in Counter(i.status for i in incidents).items()
        ],
        "corrective_actions_by_status": [
            {"name": k, "count": v} for k, v in Counter(a.status for a in actions).items()
        ],
        "compliance_by_status": [
            {"name": k, "count": v} for k, v in Counter(c.status for c in compliance).items()
        ],
        "inspections_by_status": [
            {"name": k, "count": v} for k, v in Counter(i.status for i in inspections).items()
        ],
        "environmental_alerts_breakdown": [
            {"name": k, "count": v} for k, v in Counter(r.alert_level for r in readings).items()
        ],
        "ai_events_by_review_status": [
            {"name": k, "count": v} for k, v in Counter(e.review_status for e in ai_events).items()
        ],
        "totals": {
            "incidents": len(incidents),
            "open_incidents": open_incidents,
            "corrective_actions": len(actions),
            "overdue_actions": overdue_actions,
            "compliance_records": len(compliance),
            "compliance_rate_pct": compliance_rate_pct,
            "inspections": len(inspections),
            "ai_events": len(ai_events),
            "environmental_readings": len(readings),
        },
        "real_vs_demo": real_vs_demo,
        "has_demo_data": has_demo_data,
        "applied_filters": {
            "mine_id": str(mine_filter) if mine_filter else None,
            "data_scope": data_scope,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
        },
    }


@router.get("/export/csv")
def export_report_csv(
    dataset: str = Query(default="incidents", pattern="^(incidents|compliance|corrective_actions|environmental)$"),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    data_scope: str = Query(default="all", pattern="^(all|operational|demo)$"),
    ctx: CurrentUserContext = Depends(require_permissions("reports:export")),
    db: Session = Depends(get_db),
):
    buf = io.StringIO()
    writer = csv.writer(buf)
    mine_filter = _resolve_mine_scope(ctx, mine_id)
    start_dt, end_dt = _resolve_date_bounds(date_from, date_to)

    if dataset == "incidents":
        writer.writerow(["Incident Number", "Mine", "Title", "Category", "Severity", "Priority", "Status", "Is Demo", "Reported At"])
        stmt = select(Incident).options(selectinload(Incident.mine)).order_by(Incident.reported_at.desc())
        if mine_filter:
            stmt = stmt.where(Incident.mine_id == mine_filter)
        if start_dt:
            stmt = stmt.where(Incident.reported_at >= start_dt)
        if end_dt:
            stmt = stmt.where(Incident.reported_at < end_dt)
        if data_scope == "operational":
            stmt = stmt.where(Incident.is_demo.is_(False))
        elif data_scope == "demo":
            stmt = stmt.where(Incident.is_demo.is_(True))
        for row in db.scalars(stmt).all():
            writer.writerow([
                _safe_csv_cell(row.incident_number),
                _safe_csv_cell(row.mine.name if row.mine else ""),
                _safe_csv_cell(row.title),
                row.category,
                row.severity,
                row.priority,
                row.status,
                "Yes" if row.is_demo else "No",
                row.reported_at.isoformat(),
            ])
    elif dataset == "compliance":
        writer.writerow(["Code", "Mine", "Requirement", "Category", "Status", "Next Review", "Expiry Date", "Is Demo", "Remarks"])
        stmt = select(ComplianceRecord).options(
            selectinload(ComplianceRecord.requirement),
            selectinload(ComplianceRecord.mine),
        )
        if mine_filter:
            stmt = stmt.where(ComplianceRecord.mine_id == mine_filter)
        if start_dt:
            stmt = stmt.where(ComplianceRecord.created_at >= start_dt)
        if end_dt:
            stmt = stmt.where(ComplianceRecord.created_at < end_dt)
        if data_scope == "operational":
            stmt = stmt.where(ComplianceRecord.is_demo.is_(False))
        elif data_scope == "demo":
            stmt = stmt.where(ComplianceRecord.is_demo.is_(True))
        for row in db.scalars(stmt).all():
            writer.writerow([
                _safe_csv_cell(row.requirement.code),
                _safe_csv_cell(row.mine.name if row.mine else ""),
                _safe_csv_cell(row.requirement.title),
                row.requirement.regulatory_category,
                row.status,
                row.next_review_date.isoformat() if row.next_review_date else "",
                row.expiry_date.isoformat() if row.expiry_date else "",
                "Yes" if row.is_demo else "No",
                _safe_csv_cell(row.remarks or ""),
            ])
    elif dataset == "corrective_actions":
        writer.writerow(["Action Code", "Mine", "Title", "Source", "Priority", "Status", "Due Date", "Is Demo"])
        stmt = select(CorrectiveAction).options(selectinload(CorrectiveAction.mine)).order_by(CorrectiveAction.due_date.asc())
        if mine_filter:
            stmt = stmt.where(CorrectiveAction.mine_id == mine_filter)
        if start_dt:
            stmt = stmt.where(CorrectiveAction.created_at >= start_dt)
        if end_dt:
            stmt = stmt.where(CorrectiveAction.created_at < end_dt)
        if data_scope == "operational":
            stmt = stmt.where(CorrectiveAction.is_demo.is_(False))
        elif data_scope == "demo":
            stmt = stmt.where(CorrectiveAction.is_demo.is_(True))
        for row in db.scalars(stmt).all():
            writer.writerow([
                _safe_csv_cell(row.action_code),
                _safe_csv_cell(row.mine.name if row.mine else ""),
                _safe_csv_cell(row.title),
                row.source_type,
                row.priority,
                row.status,
                row.due_date.isoformat(),
                "Yes" if row.is_demo else "No",
            ])
    else:
        writer.writerow(["Sensor", "Parameter", "Value", "Unit", "Alert Level", "Is Simulated", "Recorded At"])
        stmt = (
            select(EnvironmentalReading)
            .options(selectinload(EnvironmentalReading.sensor))
            .order_by(EnvironmentalReading.recorded_at.desc())
            .limit(500)
        )
        if mine_filter:
            stmt = stmt.where(EnvironmentalReading.mine_id == mine_filter)
        if start_dt:
            stmt = stmt.where(EnvironmentalReading.recorded_at >= start_dt)
        if end_dt:
            stmt = stmt.where(EnvironmentalReading.recorded_at < end_dt)
        if data_scope == "operational":
            stmt = stmt.where(EnvironmentalReading.is_simulated.is_(False))
        elif data_scope == "demo":
            stmt = stmt.where(EnvironmentalReading.is_simulated.is_(True))
        for row in db.scalars(stmt).all():
            writer.writerow([
                _safe_csv_cell(row.sensor.sensor_code if row.sensor else ""),
                row.parameter_type,
                row.value,
                row.unit,
                row.alert_level,
                "Yes" if row.is_simulated else "No",
                row.recorded_at.isoformat(),
            ])

    buf.seek(0)
    filename = f"mineguard_{dataset}_{data_scope}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/pdf")
def export_governance_pdf(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    data_scope: str = Query(default="all", pattern="^(all|operational|demo)$"),
    ctx: CurrentUserContext = Depends(require_permissions("reports:export")),
    db: Session = Depends(get_db),
):
    mine_filter = _resolve_mine_scope(ctx, mine_id)
    start_dt, end_dt = _resolve_date_bounds(date_from, date_to)

    mine_label = "All Configured Mines"
    if mine_filter:
        mine_obj = db.get(Mine, mine_filter)
        mine_label = f"{mine_obj.name} ({mine_obj.code})" if mine_obj else str(mine_filter)

    inc_stmt = select(Incident).order_by(Incident.reported_at.desc())
    comp_stmt = select(ComplianceRecord).options(selectinload(ComplianceRecord.requirement))
    ca_stmt = select(CorrectiveAction)
    insp_stmt = select(Inspection)

    if mine_filter:
        inc_stmt = inc_stmt.where(Incident.mine_id == mine_filter)
        comp_stmt = comp_stmt.where(ComplianceRecord.mine_id == mine_filter)
        ca_stmt = ca_stmt.where(CorrectiveAction.mine_id == mine_filter)
        insp_stmt = insp_stmt.where(Inspection.mine_id == mine_filter)

    if start_dt:
        inc_stmt = inc_stmt.where(Incident.reported_at >= start_dt)
        comp_stmt = comp_stmt.where(ComplianceRecord.created_at >= start_dt)
        ca_stmt = ca_stmt.where(CorrectiveAction.created_at >= start_dt)
        insp_stmt = insp_stmt.where(Inspection.scheduled_at >= start_dt)

    if end_dt:
        inc_stmt = inc_stmt.where(Incident.reported_at < end_dt)
        comp_stmt = comp_stmt.where(ComplianceRecord.created_at < end_dt)
        ca_stmt = ca_stmt.where(CorrectiveAction.created_at < end_dt)
        insp_stmt = insp_stmt.where(Inspection.scheduled_at < end_dt)

    incidents = _filter_demo_rows(db.scalars(inc_stmt).all(), data_scope, "is_demo")
    compliance = _filter_demo_rows(db.scalars(comp_stmt).all(), data_scope, "is_demo")
    actions = _filter_demo_rows(db.scalars(ca_stmt).all(), data_scope, "is_demo")
    inspections = _filter_demo_rows(db.scalars(insp_stmt).all(), data_scope, "is_demo")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_fill_color(15, 34, 61)
    pdf.rect(0, 0, 210, 30, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_xy(10, 6)
    pdf.cell(0, 7, "MineGuard Nexus - Governance & Compliance Summary Report")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_xy(10, 14)
    pdf.cell(
        0,
        5,
        _latin1_safe(
            f"Generated UTC: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} | Requested by: {ctx.user.full_name}",
            110,
        ),
    )
    pdf.set_xy(10, 20)
    date_window = ""
    if date_from or date_to:
        date_window = f" | Period: {date_from.isoformat() if date_from else 'Start'} to {date_to.isoformat() if date_to else 'Present'}"
    pdf.cell(
        0,
        5,
        _latin1_safe(
            f"Mine Scope: {mine_label} | Data Scope: {DATA_SCOPE_LABELS[data_scope]}{date_window}",
            115,
        ),
    )

    pdf.set_text_color(20, 20, 20)
    pdf.set_y(36)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "1. Executive Summary", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9.5)

    op_inc = sum(1 for i in incidents if not i.is_demo)
    demo_inc = sum(1 for i in incidents if i.is_demo)
    open_inc = sum(1 for i in incidents if i.status not in {"resolved", "closed"})
    pending_ca = sum(1 for a in actions if a.status not in {"verified", "closed"})
    compliant_cnt = sum(1 for c in compliance if c.status == "compliant")
    comp_pct = round((compliant_cnt / len(compliance)) * 100, 1) if compliance else 0.0
    completed_insp = sum(1 for i in inspections if i.status == "completed")

    pdf.cell(
        0,
        6,
        f"Incidents: {len(incidents)} total (Open: {open_inc} | Operational: {op_inc}, Demo: {demo_inc})",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(
        0,
        6,
        f"Corrective Actions: {len(actions)} total | Pending Verification/Closure: {pending_ca}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(
        0,
        6,
        f"Statutory Compliance Rate: {comp_pct}% ({compliant_cnt}/{len(compliance)} records compliant)",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(
        0,
        6,
        f"Safety Inspections: {len(inspections)} total | Completed: {completed_insp}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "2. Recent Safety Incidents", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    if not incidents:
        pdf.cell(0, 6, "No incidents recorded within selected scope.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for inc in incidents[:15]:
            demo_tag = " [DEMO]" if inc.is_demo else ""
            safe_title = _latin1_safe(inc.title, 66)
            pdf.cell(
                0,
                6,
                f"- [{inc.incident_number}]{demo_tag} ({inc.severity.upper()} / {inc.status}) {safe_title}",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "3. Statutory Compliance Status", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    if not compliance:
        pdf.cell(0, 6, "No compliance records within selected scope.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for rec in compliance[:15]:
            demo_tag = " [DEMO]" if rec.is_demo else ""
            safe_req = _latin1_safe(rec.requirement.title, 64)
            pdf.cell(
                0,
                6,
                f"- [{rec.requirement.code}]{demo_tag} ({rec.status.upper()}) {safe_req}",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )

    pdf_bytes = bytes(pdf.output())
    filename = f"mineguard_governance_report_{data_scope}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
