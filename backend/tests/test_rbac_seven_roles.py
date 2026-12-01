"""Comprehensive RBAC, cross-mine isolation, and privilege-escalation tests for all 7 roles."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.rbac import ALL_PERMISSIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.core.seed import seed_rbac
from app.main import app
from app.models import (
    AIDetectionEvent,
    AlertThreshold,
    Attachment,
    AuditLog,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    Department,
    EnvironmentalReading,
    EnvironmentalSensor,
    Incident,
    Inspection,
    InspectionChecklist,
    Mine,
    MineLocation,
    Role,
    SystemSetting,
    User,
    UserRole,
    Worker,
)
from app.services.storage_service import storage_service

ALL_ROLES = [
    "super_admin",
    "mine_manager",
    "safety_officer",
    "environmental_officer",
    "compliance_officer",
    "site_supervisor",
    "worker",
]


@pytest.fixture(scope="module")
def rbac_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("rbac_audit")
    db_file = tmp_dir / "rbac_test.db"
    orig_storage_root = storage_service.root
    storage_service.root = tmp_dir / "storage"
    storage_service.root.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    with SessionLocal() as db:
        role_map = seed_rbac(db)

        mine_a = Mine(code="MINE-A", name="Mine A", mine_type="underground", state="Jharkhand", district="Dhanbad")
        mine_b = Mine(code="MINE-B", name="Mine B", mine_type="opencast", state="Chhattisgarh", district="Korba")
        db.add_all([mine_a, mine_b])
        db.flush()

        dept_a = Department(mine_id=mine_a.id, code="OPS-A", name="Mine A Ops")
        dept_b = Department(mine_id=mine_b.id, code="OPS-B", name="Mine B Ops")
        db.add_all([dept_a, dept_b])
        db.flush()

        loc_a = MineLocation(mine_id=mine_a.id, department_id=dept_a.id, code="LOC-A1", name="Panel A1")
        loc_b = MineLocation(mine_id=mine_b.id, department_id=dept_b.id, code="LOC-B1", name="Bench B1")
        db.add_all([loc_a, loc_b])
        db.flush()

        pw_hash = hash_password("RbacPass!123")
        users: dict[str, User] = {}
        for idx, role_code in enumerate(ALL_ROLES, start=1):
            u = User(
                email=f"{role_code}@rbac.test",
                password_hash=pw_hash,
                full_name=f"Test {role_code}",
                employee_code=f"EMP-A-{idx:03d}",
                status="active",
                is_verified=True,
                mine_id=None if role_code == "super_admin" else mine_a.id,
                department_id=None if role_code == "super_admin" else dept_a.id,
                assigned_location_id=None if role_code == "super_admin" else loc_a.id,
            )
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=role_map[role_code].id))
            users[role_code] = u

        # Second worker in Mine A + Safety Officer in Mine B for horizontal/cross-mine tests
        worker_a2 = User(
            email="worker2@rbac.test",
            password_hash=pw_hash,
            full_name="Mine A Worker 2",
            employee_code="EMP-A-099",
            status="active",
            is_verified=True,
            mine_id=mine_a.id,
            department_id=dept_a.id,
        )
        safety_b = User(
            email="safety_b@rbac.test",
            password_hash=pw_hash,
            full_name="Mine B Safety Officer",
            employee_code="EMP-B-001",
            status="active",
            is_verified=True,
            mine_id=mine_b.id,
            department_id=dept_b.id,
        )
        db.add_all([worker_a2, safety_b])
        db.flush()
        db.add(UserRole(user_id=worker_a2.id, role_id=role_map["worker"].id))
        db.add(UserRole(user_id=safety_b.id, role_id=role_map["safety_officer"].id))

        # Worker directory entries
        db.add_all([
            Worker(
                user_id=users["worker"].id,
                employee_id="EMP-A-007",
                full_name="Test worker",
                designation="Loader",
                shift="day",
                mine_id=mine_a.id,
                department_id=dept_a.id,
                contact_number="9999900001",
                medical_fitness_status="fit",
            ),
            Worker(
                user_id=worker_a2.id,
                employee_id="EMP-A-099",
                full_name="Mine A Worker 2",
                designation="Driller",
                shift="day",
                mine_id=mine_a.id,
                department_id=dept_a.id,
                contact_number="9999900002",
                medical_fitness_status="fit",
            ),
        ])

        # Mine A & Mine B Incidents
        inc_a = Incident(
            incident_number="INC-A-001",
            title="Mine A Roof Hazard",
            description="Loose roof plate observed in Panel A1.",
            category="unsafe_working_conditions",
            severity="high",
            priority="high",
            status="reported",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            location_id=loc_a.id,
            reported_by=users["worker"].id,
        )
        inc_a2 = Incident(
            incident_number="INC-A-002",
            title="Mine A Worker 2 Incident",
            description="Reported by second worker in Mine A.",
            category="worker_reported",
            severity="medium",
            priority="medium",
            status="reported",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            reported_by=worker_a2.id,
        )
        inc_b = Incident(
            incident_number="INC-B-001",
            title="Mine B Bench Hazard",
            description="Haul road berm crack in Mine B.",
            category="unsafe_working_conditions",
            severity="high",
            priority="high",
            status="reported",
            mine_id=mine_b.id,
            department_id=dept_b.id,
            location_id=loc_b.id,
            reported_by=safety_b.id,
        )
        db.add_all([inc_a, inc_a2, inc_b])
        db.flush()

        # Mine A & Mine B Corrective Actions
        now = datetime.now(timezone.utc)
        ca_a = CorrectiveAction(
            action_code="CA-A-001",
            title="Mine A Remediation",
            description="Fix roof support",
            source_type="incident",
            incident_id=inc_a.id,
            mine_id=mine_a.id,
            department_id=dept_a.id,
            assigned_to=users["site_supervisor"].id,
            created_by=users["safety_officer"].id,
            priority="high",
            status="in_progress",
            due_date=now + timedelta(days=2),
        )
        ca_b = CorrectiveAction(
            action_code="CA-B-001",
            title="Mine B Remediation",
            description="Repair Mine B berm",
            source_type="incident",
            incident_id=inc_b.id,
            mine_id=mine_b.id,
            department_id=dept_b.id,
            assigned_to=safety_b.id,
            created_by=safety_b.id,
            priority="high",
            status="evidence_submitted",
            due_date=now + timedelta(days=2),
        )
        db.add_all([ca_a, ca_b])
        db.flush()

        # Compliance Requirement + Mine A & Mine B Records
        req = ComplianceRequirement(
            code="REQ-RBAC-01",
            title="Ventilation Register",
            regulatory_category="Ventilation",
            authority_reference="CMR 2017 Reg. 153",
            description="Daily gas check register.",
            frequency="daily",
        )
        db.add(req)
        db.flush()

        comp_a = ComplianceRecord(requirement_id=req.id, mine_id=mine_a.id, department_id=dept_a.id, status="pending_evidence")
        comp_b = ComplianceRecord(requirement_id=req.id, mine_id=mine_b.id, department_id=dept_b.id, status="pending_evidence")
        db.add_all([comp_a, comp_b])
        db.flush()

        # Mine A & Mine B Inspections
        insp_a = Inspection(
            inspection_code="INSP-A-001",
            title="Mine A Safety Walk",
            category="workplace_safety",
            mine_id=mine_a.id,
            department_id=dept_a.id,
            inspector_id=users["safety_officer"].id,
            scheduled_at=now + timedelta(days=1),
            status="scheduled",
        )
        insp_b = Inspection(
            inspection_code="INSP-B-001",
            title="Mine B Safety Walk",
            category="workplace_safety",
            mine_id=mine_b.id,
            department_id=dept_b.id,
            inspector_id=safety_b.id,
            scheduled_at=now + timedelta(days=1),
            status="scheduled",
        )
        db.add_all([insp_a, insp_b])
        db.flush()
        chk_b = InspectionChecklist(inspection_id=insp_b.id, item_text="Check Mine B gate", sort_order=1)
        db.add(chk_b)
        db.flush()

        # Environmental Sensors, Readings, Thresholds
        th_global = AlertThreshold(parameter_type="methane", mine_id=None, unit="% v/v", warning_max=0.75, critical_max=1.25)
        th_b = AlertThreshold(parameter_type="dust", mine_id=mine_b.id, unit="mg/m3", warning_max=1.5, critical_max=2.0)
        sensor_a = EnvironmentalSensor(sensor_code="SENS-A-CH4", name="Mine A CH4", parameter_type="methane", unit="% v/v", mine_id=mine_a.id)
        sensor_b = EnvironmentalSensor(sensor_code="SENS-B-CH4", name="Mine B CH4", parameter_type="methane", unit="% v/v", mine_id=mine_b.id)
        db.add_all([th_global, th_b, sensor_a, sensor_b])
        db.flush()
        db.add(EnvironmentalReading(sensor_id=sensor_a.id, mine_id=mine_a.id, parameter_type="methane", value=0.45, unit="% v/v", alert_level="normal", is_simulated=True))

        # AI Detection events + stored files
        ai_rel_a, _ = storage_service.save_bytes(b"fake-jpg-a", "ai_annotated", "frame_a.jpg")
        ai_rel_b, _ = storage_service.save_bytes(b"fake-jpg-b", "ai_annotated", "frame_b.jpg")
        ai_a = AIDetectionEvent(
            event_code="AI-A-001",
            model_name="yolov8n.onnx",
            media_path=ai_rel_a,
            annotated_media_path=ai_rel_a,
            mine_id=mine_a.id,
            uploaded_by=users["safety_officer"].id,
            detections_json=[],
            detected_classes=["person"],
            max_confidence=0.85,
            review_status="pending_review",
        )
        ai_b = AIDetectionEvent(
            event_code="AI-B-001",
            model_name="yolov8n.onnx",
            media_path=ai_rel_b,
            annotated_media_path=ai_rel_b,
            mine_id=mine_b.id,
            uploaded_by=safety_b.id,
            detections_json=[],
            detected_classes=["person"],
            max_confidence=0.85,
            review_status="pending_review",
        )
        db.add_all([ai_a, ai_b])

        # Compliance attachment in Mine A & Mine B
        att_rel_a, _ = storage_service.save_bytes(b"compliance-doc-a", "evidence_compliance", "comp_a.txt")
        att_rel_b, _ = storage_service.save_bytes(b"compliance-doc-b", "evidence_compliance", "comp_b.txt")
        att_a = Attachment(
            uploaded_by=users["compliance_officer"].id,
            entity_type="compliance",
            entity_id=str(comp_a.id),
            original_filename="comp_a.txt",
            stored_path=att_rel_a,
            content_type="text/plain",
            file_size_bytes=16,
        )
        att_b = Attachment(
            uploaded_by=safety_b.id,
            entity_type="compliance",
            entity_id=str(comp_b.id),
            original_filename="comp_b.txt",
            stored_path=att_rel_b,
            content_type="text/plain",
            file_size_bytes=16,
        )
        db.add_all([att_a, att_b])

        # Audit logs for Mine A, Mine B, and Global Super Admin
        db.add_all([
            AuditLog(user_id=users["safety_officer"].id, action="mine_a_action", entity_type="incident", entity_id=str(inc_a.id)),
            AuditLog(user_id=safety_b.id, action="mine_b_action", entity_type="incident", entity_id=str(inc_b.id)),
            AuditLog(user_id=users["super_admin"].id, action="global_admin_action", entity_type="system_setting", entity_id="k"),
        ])

        db.add(SystemSetting(key="audit_test_key", value_json={"enabled": True}))
        db.commit()

        ids = {
            "mine_a": str(mine_a.id),
            "mine_b": str(mine_b.id),
            "inc_a": str(inc_a.id),
            "inc_a2": str(inc_a2.id),
            "inc_b": str(inc_b.id),
            "ca_a": str(ca_a.id),
            "ca_b": str(ca_b.id),
            "req": str(req.id),
            "comp_a": str(comp_a.id),
            "comp_b": str(comp_b.id),
            "insp_a": str(insp_a.id),
            "insp_b": str(insp_b.id),
            "chk_b": str(chk_b.id),
            "th_global": str(th_global.id),
            "th_b": str(th_b.id),
            "sensor_a": str(sensor_a.id),
            "sensor_b": str(sensor_b.id),
            "ai_a": str(ai_a.id),
            "ai_b": str(ai_b.id),
            "ai_rel_a": ai_rel_a,
            "ai_rel_b": ai_rel_b,
            "att_a": str(att_a.id),
            "att_b": str(att_b.id),
            "users": {k: str(v.id) for k, v in users.items()},
            "safety_b": str(safety_b.id),
        }

    app.dependency_overrides[get_db] = _override_get_db
    tokens = {
        role_code: create_access_token(ids["users"][role_code], [role_code])
        for role_code in ALL_ROLES
    }
    headers = {role_code: {"Authorization": f"Bearer {tok}"} for role_code, tok in tokens.items()}

    with TestClient(app) as client:
        yield {"client": client, "headers": headers, "ids": ids, "SessionLocal": SessionLocal}

    app.dependency_overrides.clear()
    storage_service.root = orig_storage_root
    engine.dispose()


def test_role_definitions_and_frontend_permission_parity():
    assert len(ROLE_DEFINITIONS) == 7
    assert set(ROLE_PERMISSION_MAP.keys()) == set(ALL_ROLES)
    assert ROLE_PERMISSION_MAP["super_admin"] == ALL_PERMISSIONS

    # Verify PortalLayout.tsx and App.tsx only reference valid backend permissions and stay aligned
    repo_root = Path(__file__).resolve().parents[2]
    layout_src = (repo_root / "frontend/src/layouts/PortalLayout.tsx").read_text(encoding="utf-8")
    app_src = (repo_root / "frontend/src/App.tsx").read_text(encoding="utf-8")

    nav_perms = set(re.findall(r"permission:\s*'([^']+)'", layout_src))
    route_perms = set(re.findall(r'permission="([^"]+)"', app_src))

    assert nav_perms == route_perms
    assert nav_perms.issubset(ALL_PERMISSIONS)


@pytest.mark.parametrize(
    "endpoint,required_perm",
    [
        ("/api/v1/dashboard/overview", "dashboard:view"),
        ("/api/v1/incidents", "incidents:view"),
        ("/api/v1/ai-monitoring/model-info", "ai_monitoring:view"),
        ("/api/v1/ai-monitoring/events", "ai_monitoring:view"),
        ("/api/v1/corrective-actions", "corrective_actions:view"),
        ("/api/v1/compliance/requirements", "compliance:view"),
        ("/api/v1/compliance/records", "compliance:view"),
        ("/api/v1/inspections", "inspections:view"),
        ("/api/v1/environmental/sensors", "environmental:view"),
        ("/api/v1/environmental/readings", "environmental:view"),
        ("/api/v1/environmental/thresholds", "environmental:view"),
        ("/api/v1/workforce", "workforce:view"),
        ("/api/v1/reports/analytics", "reports:view"),
        ("/api/v1/reports/export/csv?dataset=incidents", "reports:export"),
        ("/api/v1/reports/export/pdf", "reports:export"),
        ("/api/v1/audit/logs", "audit:view"),
        ("/api/v1/admin/users", "admin:users"),
        ("/api/v1/admin/roles", "admin:roles"),
        ("/api/v1/admin/settings", "admin:settings"),
    ],
)
def test_read_matrix_across_all_seven_roles(rbac_env, endpoint, required_perm):
    client = rbac_env["client"]
    headers = rbac_env["headers"]

    # Unauthenticated request always rejected with 401
    assert client.get(endpoint).status_code == 401

    for role_code in ALL_ROLES:
        res = client.get(endpoint, headers=headers[role_code])
        expected_allowed = required_perm in ROLE_PERMISSION_MAP[role_code]
        if expected_allowed:
            assert res.status_code == 200, f"{role_code} should access {endpoint}, got {res.status_code}: {res.text}"
        else:
            assert res.status_code == 403, f"{role_code} MUST NOT access {endpoint}, got {res.status_code}"


def test_write_permissions_and_role_isolation(rbac_env):
    client = rbac_env["client"]
    h = rbac_env["headers"]
    ids = rbac_env["ids"]

    # 1. Worker incident isolation + transition bypass prevention ("assigned")
    w_list = client.get("/api/v1/incidents", headers=h["worker"]).json()["items"]
    assert all(i["id"] == ids["inc_a"] for i in w_list)
    assert client.get(f"/api/v1/incidents/{ids['inc_a2']}", headers=h["worker"]).status_code == 403
    assert (
        client.post(
            f"/api/v1/incidents/{ids['inc_a']}/transition",
            json={"new_status": "assigned"},
            headers=h["worker"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/incidents/{ids['inc_a']}/assign",
            json={"assigned_to": ids["users"]["site_supervisor"]},
            headers=h["worker"],
        ).status_code
        == 403
    )

    # 2. Compliance officer cannot view environmental telemetry via dashboard
    cmp_dash = client.get("/api/v1/dashboard/overview", headers=h["compliance_officer"]).json()
    assert cmp_dash["environmental_snapshot"] == []

    # 3. Workforce privacy filtering
    sup_wf = client.get("/api/v1/workforce", headers=h["site_supervisor"]).json()["items"]
    assert len(sup_wf) == 2
    assert all(w["contact_number"] is None and w["medical_fitness_status"] == "restricted" for w in sup_wf)

    wrk_wf = client.get("/api/v1/workforce", headers=h["worker"]).json()["items"]
    assert len(wrk_wf) == 1 and wrk_wf[0]["employee_id"] == "EMP-A-007"

    mgr_wf = client.get("/api/v1/workforce", headers=h["mine_manager"]).json()["items"]
    assert len(mgr_wf) == 2 and all(w["medical_fitness_status"] == "fit" for w in mgr_wf)

    # Only super_admin can create workforce records
    for role_code in ALL_ROLES:
        if role_code == "super_admin":
            continue
        r = client.post(
            "/api/v1/workforce",
            json={"employee_id": f"X-{role_code}", "full_name": "Unauthorized", "designation": "Op", "mine_id": ids["mine_a"]},
            headers=h[role_code],
        )
        assert r.status_code == 403

    # 4. Admin assignable-users restricted from worker and site_supervisor
    assert client.get("/api/v1/admin/assignable-users", headers=h["worker"]).status_code == 403
    assert client.get("/api/v1/admin/assignable-users", headers=h["site_supervisor"]).status_code == 403
    assert client.get("/api/v1/admin/assignable-users", headers=h["safety_officer"]).status_code == 200

    # 5. File & AI media authorization
    assert client.get(f"/api/v1/files/ai-media/{ids['ai_rel_a']}", headers=h["worker"]).status_code == 403
    assert client.get(f"/api/v1/files/ai-media/{ids['ai_rel_a']}", headers=h["compliance_officer"]).status_code == 403
    assert client.get(f"/api/v1/files/ai-media/{ids['ai_rel_a']}", headers=h["safety_officer"]).status_code == 200

    assert client.get(f"/api/v1/files/{ids['att_a']}/download", headers=h["worker"]).status_code == 403
    assert client.get(f"/api/v1/files/{ids['att_a']}/download", headers=h["environmental_officer"]).status_code == 403
    assert client.get(f"/api/v1/files/{ids['att_a']}/download", headers=h["compliance_officer"]).status_code == 200
    assert client.get(f"/api/v1/files/{ids['att_a']}/download", headers=h["mine_manager"]).status_code == 200


def test_cross_mine_isolation_and_privilege_escalation_defenses(rbac_env):
    client = rbac_env["client"]
    h = rbac_env["headers"]
    ids = rbac_env["ids"]

    # Cross-mine query bypasses on departments & locations blocked
    assert client.get(f"/api/v1/admin/departments?mine_id={ids['mine_b']}", headers=h["safety_officer"]).status_code == 403
    assert client.get(f"/api/v1/admin/locations?mine_id={ids['mine_b']}", headers=h["mine_manager"]).status_code == 403
    assert client.get(f"/api/v1/admin/departments?mine_id={ids['mine_b']}", headers=h["super_admin"]).status_code == 200

    # Cross-mine AI media, AI review, CA verify, compliance, inspections, environmental, attachments, audit
    assert client.get(f"/api/v1/files/ai-media/{ids['ai_rel_b']}", headers=h["safety_officer"]).status_code == 403
    assert (
        client.post(
            f"/api/v1/ai-monitoring/events/{ids['ai_b']}/review",
            json={"review_status": "dismissed"},
            headers=h["safety_officer"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ids['ca_b']}/verify",
            json={"approved": True},
            headers=h["mine_manager"],
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/compliance/records/{ids['comp_b']}/evidence", headers=h["compliance_officer"]).status_code == 403
    assert (
        client.post(
            f"/api/v1/compliance/records/{ids['comp_b']}/evidence",
            json={"title": "Cross mine doc"},
            headers=h["compliance_officer"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/compliance/records/{ids['comp_b']}/review",
            json={"status": "compliant"},
            headers=h["compliance_officer"],
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/files/{ids['att_b']}/download", headers=h["compliance_officer"]).status_code == 403
    assert client.patch(f"/api/v1/inspections/checklists/{ids['chk_b']}", json={"status": "pass"}, headers=h["safety_officer"]).status_code == 403
    assert (
        client.post(
            f"/api/v1/inspections/{ids['insp_b']}/complete",
            json={"overall_result": "satisfactory"},
            headers=h["safety_officer"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/environmental/readings/ingest",
            json={"sensor_id": ids["sensor_b"], "value": 0.5, "is_simulated": True},
            headers=h["environmental_officer"],
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/environmental/thresholds/{ids['th_b']}",
            json={"warning_max": 1.0, "critical_max": 2.0, "is_active": True},
            headers=h["environmental_officer"],
        ).status_code
        == 403
    )

    # Audit log scoping: mine_manager sees Mine A logs only (not Mine B or global Super Admin), super_admin sees all
    mgr_actions = {row["action"] for row in client.get("/api/v1/audit/logs", headers=h["mine_manager"]).json()["items"]}
    assert "mine_a_action" in mgr_actions
    assert "mine_b_action" not in mgr_actions
    assert "global_admin_action" not in mgr_actions

    sa_actions = {row["action"] for row in client.get("/api/v1/audit/logs", headers=h["super_admin"]).json()["items"]}
    assert {"mine_a_action", "mine_b_action", "global_admin_action"}.issubset(sa_actions)

    # Public registration privilege escalation defense
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "attacker@example.com",
            "password": "StrongPass!123",
            "full_name": "Attempt Escalate",
            "roles": ["super_admin"],
            "role": "super_admin",
            "mine_id": ids["mine_a"],
        },
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["roles"] == ["worker"]

    # Super Admin self-lockout protection & empty role_codes rejection
    sa_id = ids["users"]["super_admin"]
    assert client.patch(f"/api/v1/admin/users/{sa_id}", json={"role_codes": []}, headers=h["super_admin"]).status_code == 400
    assert client.patch(f"/api/v1/admin/users/{sa_id}", json={"role_codes": ["worker"]}, headers=h["super_admin"]).status_code == 400
    assert client.patch(f"/api/v1/admin/users/{sa_id}", json={"status": "suspended"}, headers=h["super_admin"]).status_code == 400

    # Refresh token cannot be used as Bearer access token
    rt, _, _ = create_refresh_token(sa_id)
    assert client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {rt}"}).status_code == 401
