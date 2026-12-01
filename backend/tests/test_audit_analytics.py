from datetime import datetime, timedelta, timezone
import warnings

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.rbac import ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, hash_password
from app.main import app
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
    Mine,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
    Worker,
)


@pytest.fixture()
def phase9_env(tmp_path):
    db_file = tmp_path / "phase9_audit_analytics.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    with SessionLocal() as db:
        perm_objs = {}
        all_perms = sorted({p for ps in ROLE_PERMISSION_MAP.values() for p in ps})
        for code in all_perms:
            p = Permission(code=code, name=code, module=code.split(":")[0], description=code)
            db.add(p)
            perm_objs[code] = p
        db.flush()

        role_objs = {}
        for item in ROLE_DEFINITIONS:
            role = Role(code=item["code"], name=item["name"], description=item["description"])
            db.add(role)
            role_objs[item["code"]] = role
        db.flush()

        for rcode, perms in ROLE_PERMISSION_MAP.items():
            for pcode in perms:
                db.add(RolePermission(role_id=role_objs[rcode].id, permission_id=perm_objs[pcode].id))
        db.flush()

        mine_a = Mine(code="P9-A", name="Jharia Alpha Colliery", mine_type="underground", state="Jharkhand", district="Dhanbad")
        mine_b = Mine(code="P9-B", name="Korba Beta Opencast", mine_type="opencast", state="Chhattisgarh", district="Korba", is_demo=True)
        db.add_all([mine_a, mine_b])
        db.flush()

        dept_a = Department(mine_id=mine_a.id, code="SAF-A", name="Safety Dept A")
        dept_b = Department(mine_id=mine_b.id, code="SAF-B", name="Safety Dept B")
        db.add_all([dept_a, dept_b])
        db.flush()

        pw = hash_password("Phase9!TestPass1")
        sa = User(email="sa9@example.com", password_hash=pw, full_name="Platform Super Admin", employee_code="P9-SA", status="active")
        mgr_a = User(email="mgra9@example.com", password_hash=pw, full_name="Aarav Manager", employee_code="P9-MGRA", mine_id=mine_a.id, department_id=dept_a.id, status="active")
        cmp_a = User(email="cmpa9@example.com", password_hash=pw, full_name="Meera Compliance", employee_code="P9-CMPA", mine_id=mine_a.id, department_id=dept_a.id, status="active")
        mgr_b = User(email="mgrb9@example.com", password_hash=pw, full_name="Vikram Manager B", employee_code="P9-MGRB", mine_id=mine_b.id, department_id=dept_b.id, status="active")
        db.add_all([sa, mgr_a, cmp_a, mgr_b])
        db.flush()

        db.add_all([
            UserRole(user_id=sa.id, role_id=role_objs["super_admin"].id),
            UserRole(user_id=mgr_a.id, role_id=role_objs["mine_manager"].id),
            UserRole(user_id=cmp_a.id, role_id=role_objs["compliance_officer"].id),
            UserRole(user_id=mgr_b.id, role_id=role_objs["mine_manager"].id),
        ])

        now = datetime.now(timezone.utc)
        old_dt = now - timedelta(days=15)

        # Workers (1 real in A, 1 demo in A)
        db.add_all([
            Worker(employee_id="W-REAL-1", full_name="Real Worker", designation="Operator", mine_id=mine_a.id, department_id=dept_a.id, is_demo=False),
            Worker(employee_id="W-DEMO-1", full_name="Demo Worker", designation="Operator", mine_id=mine_a.id, department_id=dept_a.id, is_demo=True),
        ])

        # Incidents: 2 real in Mine A (1 recent, 1 old + CSV formula test), 1 demo in Mine A, 1 demo in Mine B
        inc_real_recent = Incident(
            incident_number="INC-P9-R1",
            title="=SUM(1,2) Roof bolt tension alert",
            description="Operational incident in Mine A.",
            category="roof_fall_risk",
            severity="critical",
            priority="urgent",
            status="investigation",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            reported_by=mgr_a.id,
            reported_at=now,
            is_demo=False,
        )
        inc_real_old = Incident(
            incident_number="INC-P9-R2",
            title="Historical conveyor guard misalignment",
            description="Older operational incident.",
            category="equipment_failure",
            severity="medium",
            priority="medium",
            status="closed",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            reported_by=mgr_a.id,
            reported_at=old_dt,
            resolved_at=old_dt + timedelta(hours=4),
            is_demo=False,
        )
        inc_demo_a = Incident(
            incident_number="INC-P9-D1",
            title="Demo PPE helmet violation",
            description="Demo record in Mine A.",
            category="ppe_violation",
            severity="high",
            priority="high",
            status="reported",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            reported_by=mgr_a.id,
            reported_at=now,
            is_demo=True,
        )
        inc_demo_b = Incident(
            incident_number="INC-P9-D2",
            title="Demo haul road dust exceedance",
            description="Demo record in Mine B.",
            category="environmental_hazard",
            severity="low",
            priority="low",
            status="reported",
            mine_id=mine_b.id,
            department_id=dept_b.id,
            reported_by=mgr_b.id,
            reported_at=now,
            is_demo=True,
        )
        db.add_all([inc_real_recent, inc_real_old, inc_demo_a, inc_demo_b])
        db.flush()

        # Corrective Actions (1 real overdue in A, 1 demo in A)
        db.add_all([
            CorrectiveAction(
                action_code="CA-P9-R1",
                title="Re-torque seam roof bolts",
                description="Immediate structural action",
                source_type="incident",
                incident_id=inc_real_recent.id,
                mine_id=mine_a.id,
                department_id=dept_a.id,
                assigned_to=mgr_a.id,
                created_by=sa.id,
                priority="urgent",
                status="assigned",
                due_date=now - timedelta(days=1),
                is_demo=False,
            ),
            CorrectiveAction(
                action_code="CA-P9-D1",
                title="Demo PPE refresher",
                description="Demo corrective action",
                source_type="incident",
                incident_id=inc_demo_a.id,
                mine_id=mine_a.id,
                department_id=dept_a.id,
                assigned_to=mgr_a.id,
                created_by=sa.id,
                priority="medium",
                status="verified",
                due_date=now + timedelta(days=3),
                is_demo=True,
            ),
        ])

        # Compliance records (1 real compliant in A, 1 demo non-compliant in A)
        req1 = ComplianceRequirement(code="CMR-P9-01", title="Ventilation Log", regulatory_category="dgms_safety", authority_reference="CMR 2017", description="Log", frequency="monthly")
        req2 = ComplianceRequirement(code="CPCB-P9-02", title="Ambient PM10 Return", regulatory_category="cpcb_environment", authority_reference="CPCB", description="Return", frequency="quarterly")
        db.add_all([req1, req2])
        db.flush()

        db.add_all([
            ComplianceRecord(requirement_id=req1.id, mine_id=mine_a.id, department_id=dept_a.id, status="compliant", is_demo=False),
            ComplianceRecord(requirement_id=req2.id, mine_id=mine_a.id, department_id=dept_a.id, status="non_compliant", is_demo=True),
        ])

        # Inspections (1 real scheduled in A, 1 demo completed in A)
        db.add_all([
            Inspection(inspection_code="INSP-P9-R1", title="Real Seam Audit", category="workplace_safety", mine_id=mine_a.id, department_id=dept_a.id, inspector_id=mgr_a.id, scheduled_at=now, status="scheduled", is_demo=False),
            Inspection(inspection_code="INSP-P9-D1", title="Demo Walk", category="ppe_audit", mine_id=mine_a.id, department_id=dept_a.id, inspector_id=mgr_a.id, scheduled_at=now, status="completed", is_demo=True),
        ])

        # AI events (1 real, 1 demo)
        db.add_all([
            AIDetectionEvent(event_code="AI-P9-R1", model_name="yolov8n.onnx", media_path="a.jpg", mine_id=mine_a.id, uploaded_by=mgr_a.id, review_status="pending_review", is_demo=False),
            AIDetectionEvent(event_code="AI-P9-D1", model_name="yolov8n.onnx", media_path="b.jpg", mine_id=mine_a.id, uploaded_by=mgr_a.id, review_status="confirmed_violation", is_demo=True),
        ])

        # Environmental sensor + 1 operational reading + 1 simulated reading
        sensor_a = EnvironmentalSensor(sensor_code="SENS-P9-CH4", name="Seam CH4", parameter_type="methane", unit="% v/v", mine_id=mine_a.id, is_demo=False)
        db.add(sensor_a)
        db.flush()
        db.add_all([
            EnvironmentalReading(sensor_id=sensor_a.id, mine_id=mine_a.id, parameter_type="methane", value=0.35, unit="% v/v", alert_level="normal", is_simulated=False, recorded_at=now - timedelta(minutes=10)),
            EnvironmentalReading(sensor_id=sensor_a.id, mine_id=mine_a.id, parameter_type="methane", value=1.40, unit="% v/v", alert_level="critical", is_simulated=True, recorded_at=now),
        ])

        # Audit logs across mines and dates
        db.add_all([
            AuditLog(user_id=mgr_a.id, action="incident_created", entity_type="incident", entity_id=str(inc_real_recent.id), new_state={"severity": "critical"}, ip_address="10.0.0.11", created_at=now),
            AuditLog(user_id=mgr_a.id, action="historical_setting_check", entity_type="compliance_record", entity_id="COMP-OLD", previous_state={"status": "pending"}, new_state={"status": "compliant"}, ip_address="10.0.0.12", created_at=old_dt),
            AuditLog(user_id=mgr_b.id, action="mine_b_audit_event", entity_type="inspection", entity_id="INSP-B", ip_address="10.0.0.21", created_at=now),
            AuditLog(user_id=sa.id, action="platform_config_updated", entity_type="system_setting", entity_id="demo_mode", ip_address="127.0.0.1", created_at=now),
        ])
        db.commit()

        ids = {
            "mine_a": str(mine_a.id),
            "mine_b": str(mine_b.id),
            "sa": str(sa.id),
            "mgr_a": str(mgr_a.id),
            "cmp_a": str(cmp_a.id),
            "today": now.date().isoformat(),
            "old_day": old_dt.date().isoformat(),
        }

    app.dependency_overrides[get_db] = _override_get_db
    headers = {
        "sa": {"Authorization": f"Bearer {create_access_token(ids['sa'], ['super_admin'])}"},
        "mgr_a": {"Authorization": f"Bearer {create_access_token(ids['mgr_a'], ['mine_manager'])}"},
        "cmp_a": {"Authorization": f"Bearer {create_access_token(ids['cmp_a'], ['compliance_officer'])}"},
    }

    with TestClient(app) as client:
        yield {"client": client, "headers": headers, "ids": ids}

    app.dependency_overrides.clear()
    engine.dispose()


def test_audit_trail_filters_scoping_and_immutability(phase9_env):
    client = phase9_env["client"]
    h = phase9_env["headers"]
    ids = phase9_env["ids"]

    # Super Admin sees all 4 logs + enriched mine metadata + available_entity_types
    res_all = client.get("/api/v1/audit/logs", headers=h["sa"])
    assert res_all.status_code == 200
    body = res_all.json()
    assert body["total"] == 4
    assert {"incident", "compliance_record", "inspection", "system_setting"}.issubset(set(body["available_entity_types"]))

    # Super Admin mine_id filter isolates Mine B logs and includes actor_mine_name
    res_b = client.get(f"/api/v1/audit/logs?mine_id={ids['mine_b']}", headers=h["sa"])
    assert res_b.status_code == 200
    assert res_b.json()["total"] == 1
    assert res_b.json()["items"][0]["action"] == "mine_b_audit_event"
    assert res_b.json()["items"][0]["actor_mine_name"] == "Korba Beta Opencast"

    # Search by actor name, IP, or entity_id
    res_search = client.get("/api/v1/audit/logs?search=Aarav", headers=h["sa"])
    assert res_search.status_code == 200
    assert res_search.json()["total"] == 2

    res_ip = client.get("/api/v1/audit/logs?search=10.0.0.12", headers=h["sa"])
    assert res_ip.status_code == 200
    assert res_ip.json()["total"] == 1
    assert res_ip.json()["items"][0]["entity_id"] == "COMP-OLD"

    # Date range filtering + invalid date range validation
    res_today = client.get(f"/api/v1/audit/logs?date_from={ids['today']}&date_to={ids['today']}", headers=h["sa"])
    assert res_today.status_code == 200
    assert res_today.json()["total"] == 3

    res_old = client.get(f"/api/v1/audit/logs?date_from={ids['old_day']}&date_to={ids['old_day']}", headers=h["sa"])
    assert res_old.status_code == 200
    assert res_old.json()["total"] == 1

    bad_range = client.get(f"/api/v1/audit/logs?date_from={ids['today']}&date_to={ids['old_day']}", headers=h["sa"])
    assert bad_range.status_code == 400

    # Cross-mine query rejected for Mine Manager
    assert client.get(f"/api/v1/audit/logs?mine_id={ids['mine_b']}", headers=h["mgr_a"]).status_code == 403

    # Immutability: no PUT/PATCH/DELETE methods exist on audit logs
    assert client.delete("/api/v1/audit/logs", headers=h["sa"]).status_code in (404, 405)
    assert client.put("/api/v1/audit/logs", json={}, headers=h["sa"]).status_code in (404, 405)
    assert client.patch("/api/v1/audit/logs", json={}, headers=h["sa"]).status_code in (404, 405)


def test_analytics_and_dashboard_real_vs_demo_separation(phase9_env):
    client = phase9_env["client"]
    h = phase9_env["headers"]
    ids = phase9_env["ids"]

    # Super Admin across all mines: 2 operational incidents + 2 demo incidents
    all_an = client.get("/api/v1/reports/analytics?data_scope=all", headers=h["sa"]).json()
    assert all_an["totals"]["incidents"] == 4
    assert all_an["real_vs_demo"]["incidents"] == {"operational": 2, "demo": 2}
    assert all_an["has_demo_data"] is True

    # Operational Only scope excludes all demo & simulated records while preserving real_vs_demo transparency
    op_an = client.get(f"/api/v1/reports/analytics?mine_id={ids['mine_a']}&data_scope=operational", headers=h["sa"]).json()
    assert op_an["totals"]["incidents"] == 2
    assert op_an["totals"]["open_incidents"] == 1
    assert op_an["totals"]["corrective_actions"] == 1
    assert op_an["totals"]["overdue_actions"] == 1
    assert op_an["totals"]["compliance_records"] == 1
    assert op_an["totals"]["compliance_rate_pct"] == 100.0
    assert op_an["totals"]["inspections"] == 1
    assert op_an["totals"]["ai_events"] == 1
    assert op_an["totals"]["environmental_readings"] == 1
    assert op_an["real_vs_demo"]["incidents"] == {"operational": 2, "demo": 1}
    assert op_an["real_vs_demo"]["environmental_readings"] == {"operational": 1, "simulated": 1}

    # Demo Only scope isolates demo/simulated data cleanly
    demo_an = client.get(f"/api/v1/reports/analytics?mine_id={ids['mine_a']}&data_scope=demo", headers=h["sa"]).json()
    assert demo_an["totals"]["incidents"] == 1
    assert demo_an["totals"]["compliance_rate_pct"] == 0.0
    assert demo_an["totals"]["environmental_readings"] == 1

    # Date filter restricts to today's operational incident (excludes 15-day-old incident)
    today_op = client.get(
        f"/api/v1/reports/analytics?mine_id={ids['mine_a']}&data_scope=operational&date_from={ids['today']}&date_to={ids['today']}",
        headers=h["sa"],
    ).json()
    assert today_op["totals"]["incidents"] == 1

    # Cross-mine analytics & dashboard access blocked for Mine Manager A
    assert client.get(f"/api/v1/reports/analytics?mine_id={ids['mine_b']}", headers=h["mgr_a"]).status_code == 403
    assert client.get(f"/api/v1/dashboard/overview?mine_id={ids['mine_b']}", headers=h["mgr_a"]).status_code == 403

    # Dashboard overview real vs demo filtering for Mine Manager A
    dash_op = client.get("/api/v1/dashboard/overview?data_scope=operational", headers=h["mgr_a"]).json()
    assert dash_op["kpis"]["total_workers"] == 1
    assert dash_op["kpis"]["active_incidents"] == 1
    assert dash_op["kpis"]["compliance_percentage"] == 100.0
    assert dash_op["kpis"]["environmental_status"] == "normal"
    assert dash_op["kpis"]["environmental_is_simulated"] is False
    assert dash_op["data_breakdown"]["operational_incidents"] == 2
    assert dash_op["data_breakdown"]["demo_incidents"] == 1
    assert dash_op["data_breakdown"]["has_demo_data"] is True
    assert all(inc["is_demo"] is False for inc in dash_op["recent_incidents"])

    dash_demo = client.get("/api/v1/dashboard/overview?data_scope=demo", headers=h["mgr_a"]).json()
    assert dash_demo["kpis"]["total_workers"] == 1
    assert dash_demo["kpis"]["active_incidents"] == 1
    assert dash_demo["kpis"]["compliance_percentage"] == 0.0
    assert dash_demo["kpis"]["environmental_status"] == "critical"
    assert dash_demo["kpis"]["environmental_is_simulated"] is True
    assert all(inc["is_demo"] is True for inc in dash_demo["recent_incidents"])

    # Compliance Officer still gets empty environmental_snapshot (RBAC preserved)
    cmp_dash = client.get("/api/v1/dashboard/overview?data_scope=all", headers=h["cmp_a"]).json()
    assert cmp_dash["environmental_snapshot"] == []


def test_csv_and_pdf_exports_with_scope_and_zero_fpdf_warnings(phase9_env):
    client = phase9_env["client"]
    h = phase9_env["headers"]
    ids = phase9_env["ids"]

    # Incidents CSV (operational only) + CSV formula-injection neutralization
    csv_inc = client.get(
        f"/api/v1/reports/export/csv?dataset=incidents&mine_id={ids['mine_a']}&data_scope=operational",
        headers=h["sa"],
    )
    assert csv_inc.status_code == 200
    assert "text/csv" in csv_inc.headers["content-type"]
    lines = csv_inc.text.strip().splitlines()
    assert "Is Demo" in lines[0]
    assert len(lines) == 3  # header + 2 operational incidents
    assert "'=SUM(1,2) Roof bolt tension alert" in csv_inc.text
    assert "INC-P9-D1" not in csv_inc.text

    # Compliance, Corrective Actions, and Environmental CSV datasets
    for dataset in ("compliance", "corrective_actions", "environmental"):
        res = client.get(
            f"/api/v1/reports/export/csv?dataset={dataset}&mine_id={ids['mine_a']}&data_scope=demo",
            headers=h["sa"],
        )
        assert res.status_code == 200
        assert len(res.text.strip().splitlines()) == 2  # header + 1 demo/simulated row

    # Cross-mine export blocked
    assert (
        client.get(
            f"/api/v1/reports/export/csv?dataset=incidents&mine_id={ids['mine_b']}",
            headers=h["mgr_a"],
        ).status_code
        == 403
    )

    # PDF export emits zero fpdf deprecation warnings and returns valid PDF payload
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pdf_res = client.get(
            f"/api/v1/reports/export/pdf?mine_id={ids['mine_a']}&data_scope=all&date_from={ids['old_day']}&date_to={ids['today']}",
            headers=h["sa"],
        )
    assert pdf_res.status_code == 200
    assert "application/pdf" in pdf_res.headers["content-type"]
    assert pdf_res.content.startswith(b"%PDF-")

    fpdf_deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning) and "ln" in str(w.message).lower()
    ]
    assert fpdf_deprecations == [], f"Unexpected fpdf2 deprecation warnings: {[str(w.message) for w in fpdf_deprecations]}"
