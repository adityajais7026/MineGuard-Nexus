"""End-to-end automated verification for all 7 demonstration roles, role dashboards, RBAC isolation, and Workflows A-D."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.api.routes import auth as auth_route
from app.core import seed as seed_mod
from app.core.database import Base, get_db
from app.core.seed import DEMO_EMAIL_DOMAIN, DEMO_ROLE_DIRECTORY, seed_demo_data
from app.main import app
from app.models import (
    AIDetectionEvent,
    ComplianceRecord,
    CorrectiveAction,
    EnvironmentalSensor,
    Inspection,
    Mine,
    MineLocation,
    Notification,
    User,
)
from app.services.storage_service import storage_service


@pytest.fixture(scope="module")
def demo_e2e_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("demo_e2e")
    db_file = tmp_dir / "demo_workflows_e2e.db"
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

    orig_seed_settings = seed_mod.get_settings
    seed_mod.get_settings = lambda: SimpleNamespace(
        ENVIRONMENT="development",
        DEMO_MODE=False,
        ENABLE_DEMO_SEED=True,
    )

    try:
        with SessionLocal() as db:
            seed_res = seed_demo_data(
                db,
                include_demo_users=True,
                generate_passwords=True,
                include_demo_superadmin=True,
            )
            creds = seed_res["provisioned_credentials"]

            mines = {m.code: m for m in db.scalars(select(Mine)).all()}
            users = {u.email: u for u in db.scalars(select(User)).all()}
            locs = {loc.code: loc for loc in db.scalars(select(MineLocation)).all()}
            sensors = {s.sensor_code: s for s in db.scalars(select(EnvironmentalSensor)).all()}
            ai_pending_dhn = db.scalar(
                select(AIDetectionEvent).where(
                    AIDetectionEvent.mine_id == mines["DEMO-DHN-001"].id,
                    AIDetectionEvent.review_status == "pending_review",
                    AIDetectionEvent.violation_flag.is_(True),
                )
            )
            insp_safety_dhn = db.scalar(
                select(Inspection).where(
                    Inspection.mine_id == mines["DEMO-DHN-001"].id,
                    Inspection.inspector_id == users[f"safety@{DEMO_EMAIL_DOMAIN}"].id,
                    Inspection.status != "completed",
                )
            )
            if insp_safety_dhn is None:
                insp_safety_dhn = Inspection(
                    inspection_code="INSP-TEST-SAF-01",
                    title="Safety Officer Exclusive Walk",
                    category="workplace_safety",
                    mine_id=mines["DEMO-DHN-001"].id,
                    inspector_id=users[f"safety@{DEMO_EMAIL_DOMAIN}"].id,
                    scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
                    status="scheduled",
                    is_demo=True,
                )
                db.add(insp_safety_dhn)
                db.commit()

            comp_noncomp_dhn = db.scalar(
                select(ComplianceRecord).where(
                    ComplianceRecord.mine_id == mines["DEMO-DHN-001"].id,
                    ComplianceRecord.status == "non_compliant",
                )
            )
            ca_worker_open = db.scalar(
                select(CorrectiveAction).where(
                    CorrectiveAction.assigned_to == users[f"worker@{DEMO_EMAIL_DOMAIN}"].id,
                    CorrectiveAction.status == "assigned",
                )
            )
            ca_sup_open = db.scalar(
                select(CorrectiveAction).where(
                    CorrectiveAction.assigned_to == users[f"supervisor@{DEMO_EMAIL_DOMAIN}"].id,
                    CorrectiveAction.status == "in_progress",
                )
            )

            ids = {
                "dhn": str(mines["DEMO-DHN-001"].id),
                "bkr": str(mines["DEMO-BKR-002"].id),
                "jhr": str(mines["DEMO-JHR-003"].id),
                "loc_s3": str(locs["DHN-UG-S3"].id),
                "sensor_ch4": str(sensors["SIM-DHN-CH4-01"].id),
                "ai_pending_dhn": str(ai_pending_dhn.id),
                "insp_safety_dhn": str(insp_safety_dhn.id),
                "comp_noncomp_dhn": str(comp_noncomp_dhn.id),
                "ca_worker_open": str(ca_worker_open.id),
                "ca_sup_open": str(ca_sup_open.id),
                "users": {
                    entry["role"]: str(users[entry["email"]].id) for entry in DEMO_ROLE_DIRECTORY
                },
            }

        def _override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db

        with TestClient(app) as client:
            headers: dict[str, dict[str, str]] = {}
            for entry in DEMO_ROLE_DIRECTORY:
                role_code = entry["role"]
                login = client.post(
                    "/api/v1/auth/login",
                    json={"email": entry["email"], "password": creds[role_code]["password"]},
                )
                assert login.status_code == 200, f"Login failed for {role_code}: {login.text}"
                headers[role_code] = {"Authorization": f"Bearer {login.json()['access_token']}"}

            yield {
                "client": client,
                "headers": headers,
                "ids": ids,
                "creds": creds,
                "SessionLocal": SessionLocal,
            }
    finally:
        seed_mod.get_settings = orig_seed_settings
        app.dependency_overrides.clear()
        storage_service.root = orig_storage_root
        engine.dispose()


def test_demo_login_config_flag_and_zero_password_exposure(demo_e2e_env, monkeypatch):
    client = demo_e2e_env["client"]

    # Disabled by default -> returns empty list
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=False),
    )
    res_off = client.get("/api/v1/auth/demo-config")
    assert res_off.status_code == 200
    assert res_off.json() == {"enabled": False, "label": None, "accounts": []}

    # Enabled -> lists 7 active roles with ZERO passwords or hashes
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=True),
    )
    res_on = client.get("/api/v1/auth/demo-config")
    assert res_on.status_code == 200
    body = res_on.json()
    assert body["enabled"] is True
    assert body["label"] == "DEMO ENVIRONMENT"
    assert len(body["accounts"]) == 7
    raw_json = res_on.text.lower()
    assert "password_hash" not in raw_json
    for acc in body["accounts"]:
        assert set(acc.keys()) == {"role", "label", "email", "scope"}
        assert acc["email"].endswith(f"@{DEMO_EMAIL_DOMAIN}")


def test_all_seven_role_dashboards_and_cross_mine_isolation(demo_e2e_env):
    client = demo_e2e_env["client"]
    h = demo_e2e_env["headers"]
    ids = demo_e2e_env["ids"]

    # 1. Super Admin sees all 3 mines, 21 depts, 18 locations, 7 users
    sa = client.get("/api/v1/dashboard/overview", headers=h["super_admin"]).json()
    assert sa["primary_role"] == "super_admin"
    rs_sa = sa["role_summary"]
    assert rs_sa["role"] == "super_admin"
    assert rs_sa["total_mines"] == 3
    assert rs_sa["total_departments"] == 21
    assert rs_sa["total_locations"] == 18
    assert rs_sa["total_users"] == 7
    assert len(rs_sa["mines_overview"]) == 3
    assert rs_sa["offline_sensors"] == 2
    assert rs_sa["simulated_ai_alerts"] == 26

    # 2. Mine Manager (Dhanbad Central)
    mgr = client.get("/api/v1/dashboard/overview", headers=h["mine_manager"]).json()
    assert mgr["primary_role"] == "mine_manager"
    assert mgr["role_summary"]["mine"]["code"] == "DEMO-DHN-001"
    assert mgr["role_summary"]["total_departments"] == 7
    assert mgr["role_summary"]["total_locations"] == 6
    assert mgr["role_summary"]["pending_verifications_count"] >= 1
    assert len(mgr["role_summary"]["overdue_actions"]) >= 1
    assert len(mgr["role_summary"]["high_priority_risks"]) >= 1

    # 3. Safety Officer
    saf = client.get("/api/v1/dashboard/overview", headers=h["safety_officer"]).json()
    assert saf["primary_role"] == "safety_officer"
    assert saf["role_summary"]["ai_alerts_pending"] >= 1
    assert saf["role_summary"]["ai_alerts_simulated"] >= 1
    assert saf["role_summary"]["pending_triage_count"] >= 1
    assert len(saf["role_summary"]["recent_ai_alerts"]) >= 5

    # 4. Environmental Officer
    env = client.get("/api/v1/dashboard/overview", headers=h["environmental_officer"]).json()
    assert env["primary_role"] == "environmental_officer"
    assert env["role_summary"]["total_sensors"] >= 7
    assert env["role_summary"]["offline_sensors"] >= 1
    assert env["role_summary"]["critical_sensors"] >= 1
    assert len(env["role_summary"]["active_violations"]) >= 2

    # 5. Compliance Officer (strictly zero environmental snapshot exposure!)
    cmp_d = client.get("/api/v1/dashboard/overview", headers=h["compliance_officer"]).json()
    assert cmp_d["primary_role"] == "compliance_officer"
    assert cmp_d["environmental_snapshot"] == []
    assert cmp_d["role_summary"]["total_requirements"] >= 21
    assert cmp_d["role_summary"]["status_counts"]["non_compliant"] >= 1
    assert cmp_d["role_summary"]["status_counts"]["expired"] >= 1
    assert len(cmp_d["role_summary"]["actionable_records"]) >= 5

    # 6. Site Supervisor
    sup = client.get("/api/v1/dashboard/overview", headers=h["site_supervisor"]).json()
    assert sup["primary_role"] == "site_supervisor"
    assert sup["role_summary"]["assigned_location"]["code"] == "DHN-UG-S3"
    assert sup["role_summary"]["worker_hazards_awaiting_review_count"] >= 1
    assert sup["role_summary"]["assigned_inspections_pending"] >= 1
    assert len(sup["role_summary"]["assigned_actions"]) >= 1

    # 7. Worker (strictly personal profile, 16 hazard reports, 4 personal tasks)
    wrk = client.get("/api/v1/dashboard/overview", headers=h["worker"]).json()
    assert wrk["primary_role"] == "worker"
    assert wrk["role_summary"]["profile"]["employee_id"] == "DEMO-WRK-001"
    assert wrk["role_summary"]["my_incidents_total"] == 16
    assert len(wrk["role_summary"]["my_assigned_tasks"]) == 4
    assert len(wrk["role_summary"]["safety_instructions"]) >= 3

    # Cross-mine isolation: every Dhanbad role blocked from Bokaro & Jharia
    for role_code in (
        "mine_manager",
        "safety_officer",
        "environmental_officer",
        "compliance_officer",
        "site_supervisor",
        "worker",
    ):
        assert client.get(f"/api/v1/dashboard/overview?mine_id={ids['bkr']}", headers=h[role_code]).status_code == 403
        assert client.get(f"/api/v1/incidents?mine_id={ids['jhr']}", headers=h[role_code]).status_code == 403

    # Site supervisor CANNOT conduct an inspection assigned to another inspector
    assert (
        client.post(
            f"/api/v1/inspections/{ids['insp_safety_dhn']}/complete",
            json={"overall_result": "satisfactory"},
            headers=h["site_supervisor"],
        ).status_code
        == 403
    )


def test_workflow_a_ai_safety_violation_end_to_end(demo_e2e_env):
    client = demo_e2e_env["client"]
    h = demo_e2e_env["headers"]
    ids = demo_e2e_env["ids"]

    # 1. Safety Officer confirms AI violation and escalates to an Incident assigned to Site Supervisor
    rev = client.post(
        f"/api/v1/ai-monitoring/events/{ids['ai_pending_dhn']}/review",
        json={
            "review_status": "confirmed_violation",
            "review_notes": "Verified missing safety vest via camera feed; escalating.",
            "create_incident": True,
            "incident_title": "AI Escalated PPE Non-Compliance at Loading Bay",
            "incident_category": "ppe_violation",
            "incident_severity": "high",
            "assigned_to": ids["users"]["site_supervisor"],
        },
        headers=h["safety_officer"],
    )
    assert rev.status_code == 200, rev.text
    inc_id = rev.json()["created_incident_id"]
    assert inc_id is not None

    # 2. Safety Officer creates Corrective Action assigned to Site Supervisor
    ca_res = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Enforce reflective vest checkpoint and supervisor toolbox briefing",
            "description": "Issue replacement vests and verify 100% compliance on shift roster.",
            "source_type": "ai_detection",
            "incident_id": inc_id,
            "mine_id": ids["dhn"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "high",
            "due_date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        },
        headers=h["safety_officer"],
    )
    assert ca_res.status_code == 201, ca_res.text
    ca_id = ca_res.json()["id"]

    # Incident automatically transitioned to action_required
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=h["safety_officer"]).json()["status"] == "action_required"

    # 3. Site Supervisor uploads evidence & submits completion progress
    up = client.post(
        "/api/v1/files/upload",
        files={"file": ("vest_briefing.txt", b"Shift briefing completed and signed.", "text/plain")},
        data={"entity_type": "corrective_action", "entity_id": ca_id},
        headers=h["site_supervisor"],
    )
    assert up.status_code == 201, up.text
    att_id = up.json()["id"]

    prog = client.post(
        f"/api/v1/corrective-actions/{ca_id}/progress",
        json={
            "status": "evidence_submitted",
            "notes": "Vests issued and checkpoint signed off.",
            "attachment_id": att_id,
        },
        headers=h["site_supervisor"],
    )
    assert prog.status_code == 200, prog.text
    assert prog.json()["status"] == "evidence_submitted"

    # Incident automatically moved to pending_verification
    assert (
        client.get(f"/api/v1/incidents/{inc_id}", headers=h["safety_officer"]).json()["status"]
        == "pending_verification"
    )

    # Separation of duties: Site Supervisor blocked from self-verifying
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/verify",
            json={"approved": True},
            headers=h["site_supervisor"],
        ).status_code
        == 403
    )

    # 4. Safety Officer independently verifies & closes CA, resolves Incident; Mine Manager closes Incident
    ver = client.post(
        f"/api/v1/corrective-actions/{ca_id}/verify",
        json={"approved": True, "verification_notes": "Spot check confirmed all personnel wearing vests."},
        headers=h["safety_officer"],
    )
    assert ver.status_code == 200, ver.text
    assert ver.json()["status"] == "closed"

    res_inc = client.post(
        f"/api/v1/incidents/{inc_id}/transition",
        json={"new_status": "resolved", "notes": "CA verified compliant.", "resolution_summary": "PPE compliance restored."},
        headers=h["safety_officer"],
    )
    assert res_inc.status_code == 200
    cls_inc = client.post(
        f"/api/v1/incidents/{inc_id}/transition",
        json={"new_status": "closed", "notes": "Closed by Mine Manager."},
        headers=h["mine_manager"],
    )
    assert cls_inc.status_code == 200
    assert cls_inc.json()["status"] == "closed"

    # 5. Mine Manager & Compliance Officer verify full audit trail
    mgr_audit = {
        row["action"]
        for row in client.get("/api/v1/audit/logs?limit=100", headers=h["mine_manager"]).json()["items"]
    }
    assert {
        "ai_detection_reviewed",
        "corrective_action_created",
        "corrective_action_progress",
        "corrective_action_verified",
        "incident_status_transition",
    }.issubset(mgr_audit)

    # Confirm Site Supervisor received CA assignment notification
    sup_notifs = client.get("/api/v1/notifications?limit=25", headers=h["site_supervisor"]).json()["items"]
    assert any(n["event_type"] == "corrective_action_assigned" for n in sup_notifs)


def test_workflow_b_worker_hazard_report_end_to_end(demo_e2e_env):
    client = demo_e2e_env["client"]
    h = demo_e2e_env["headers"]
    ids = demo_e2e_env["ids"]

    # 1. Worker submits hazard report
    rep = client.post(
        "/api/v1/incidents",
        json={
            "title": "Worker Reported Loose Strata Support Plate at Seam III",
            "description": "Observed vibrating roof bolt washer during morning shift haulage inspection.",
            "category": "roof_fall_risk",
            "severity": "critical",
            "priority": "urgent",
            "mine_id": ids["dhn"],
            "location_id": ids["loc_s3"],
        },
        headers=h["worker"],
    )
    assert rep.status_code == 201, rep.text
    inc_id = rep.json()["id"]
    inc_num = rep.json()["incident_number"]

    # Site Supervisor & Safety Officer received real notifications
    sup_notifs = client.get("/api/v1/notifications?limit=20", headers=h["site_supervisor"]).json()["items"]
    assert any(inc_num in n["title"] for n in sup_notifs)
    saf_notifs = client.get("/api/v1/notifications?limit=20", headers=h["safety_officer"]).json()["items"]
    assert any(inc_num in n["title"] for n in saf_notifs)

    # 2. Site Supervisor reviews hazard (reported -> under_review)
    triage = client.post(
        f"/api/v1/incidents/{inc_id}/transition",
        json={"new_status": "under_review", "notes": "Cordoned area and escalated to Safety Officer."},
        headers=h["site_supervisor"],
    )
    assert triage.status_code == 200, triage.text
    assert triage.json()["status"] == "under_review"

    # Worker receives intermediate status notification
    wrk_notifs = client.get("/api/v1/notifications?limit=20", headers=h["worker"]).json()["items"]
    assert any(inc_num in n["title"] and n["event_type"] == "incident_updated" for n in wrk_notifs)

    # 3. Safety Officer investigates, assigns supervisor & creates Corrective Action
    inv = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={"investigation_notes": "Strata torque check confirmed auxiliary bolting required."},
        headers=h["safety_officer"],
    )
    assert inv.status_code == 200
    asg = client.post(
        f"/api/v1/incidents/{inc_id}/assign",
        json={"assigned_to": ids["users"]["site_supervisor"], "notes": "Install two auxiliary resin bolts."},
        headers=h["safety_officer"],
    )
    assert asg.status_code == 200

    ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Install auxiliary resin roof bolts at Seam III",
            "description": "Torque test all adjacent roof plates to 150 Nm.",
            "source_type": "incident",
            "incident_id": inc_id,
            "mine_id": ids["dhn"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "urgent",
            "due_date": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        },
        headers=h["safety_officer"],
    )
    assert ca.status_code == 201
    ca_id = ca.json()["id"]

    # 4. Supervisor submits completion evidence; Safety Officer verifies & resolves; Mine Manager closes
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/progress",
            json={"status": "evidence_submitted", "notes": "Resin bolts installed and torque verified."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/verify",
            json={"approved": True, "verification_notes": "Verified underground strata stability."},
            headers=h["safety_officer"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "resolved", "notes": "Strata secured."},
            headers=h["safety_officer"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "closed", "notes": "Closed after verification."},
            headers=h["mine_manager"],
        ).status_code
        == 200
    )

    # Worker tracks closed status and received incident_resolution notification
    wrk_inc = client.get(f"/api/v1/incidents/{inc_id}", headers=h["worker"]).json()
    assert wrk_inc["status"] == "closed"
    wrk_notifs_final = client.get("/api/v1/notifications?limit=20", headers=h["worker"]).json()["items"]
    assert any(inc_num in n["title"] and n["event_type"] == "incident_resolution" for n in wrk_notifs_final)


def test_workflow_c_environmental_violation_end_to_end(demo_e2e_env):
    client = demo_e2e_env["client"]
    h = demo_e2e_env["headers"]
    ids = demo_e2e_env["ids"]

    # 1. Environmental Officer ingests critical CH4 spike (1.45% > 1.25% critical limit)
    ing = client.post(
        "/api/v1/environmental/readings/ingest",
        json={
            "sensor_id": ids["sensor_ch4"],
            "value": 1.45,
            "is_simulated": True,
            "source_protocol": "simulator",
            "notes": "Simulated critical methane spike for Workflow C verification",
        },
        headers=h["environmental_officer"],
    )
    assert ing.status_code == 201, ing.text
    reading_id = ing.json()["id"]
    assert ing.json()["alert_level"] == "critical"

    # Worker & Site Supervisor are strictly blocked from acknowledging environmental alerts
    assert (
        client.post(
            f"/api/v1/environmental/readings/{reading_id}/acknowledge",
            json={"notes": "Unauthorized attempt"},
            headers=h["worker"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/environmental/readings/{reading_id}/acknowledge",
            json={"notes": "Unauthorized attempt"},
            headers=h["site_supervisor"],
        ).status_code
        == 403
    )

    # 2. Environmental Officer acknowledges alert (audit-logged & notifies Mine Manager / Safety Officer)
    ack = client.post(
        f"/api/v1/environmental/readings/{reading_id}/acknowledge",
        json={"notes": "Booster ventilation fan increased to 100%; crew evacuated from panel."},
        headers=h["environmental_officer"],
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["acknowledged"] is True
    assert "[ACKNOWLEDGED by" in ack.json()["notes"]

    # 3. Environmental Officer creates Gas Exposure Incident & Remediation Corrective Action
    inc = client.post(
        "/api/v1/incidents",
        json={
            "title": "CRITICAL CH4 Breach Escalation on SIM-DHN-CH4-01",
            "description": "Methane reached 1.45% v/v in Seam III; auxiliary fan adjustment required.",
            "category": "gas_exposure",
            "severity": "critical",
            "priority": "urgent",
            "mine_id": ids["dhn"],
            "location_id": ids["loc_s3"],
        },
        headers=h["environmental_officer"],
    )
    assert inc.status_code == 201, inc.text
    inc_id = inc.json()["id"]

    ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Re-balance Seam III auxiliary ducting & confirm CH4 < 0.75%",
            "description": "Inspect brattice seals and log post-mitigation gas check.",
            "source_type": "environmental",
            "incident_id": inc_id,
            "mine_id": ids["dhn"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "urgent",
            "due_date": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        },
        headers=h["environmental_officer"],
    )
    assert ca.status_code == 201, ca.text
    ca_id = ca.json()["id"]

    # 4. Supervisor completes remediation; Environmental Officer verifies & closes CA
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/progress",
            json={"status": "evidence_submitted", "notes": "Ducting repaired; portable meter confirms 0.48% CH4."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    ver = client.post(
        f"/api/v1/corrective-actions/{ca_id}/verify",
        json={"approved": True, "verification_notes": "Confirmed CH4 stabilized below 0.50%."},
        headers=h["environmental_officer"],
    )
    assert ver.status_code == 200
    assert ver.json()["status"] == "closed"

    # Audit trail records environmental alert acknowledgement
    audit_actions = {
        row["action"]
        for row in client.get("/api/v1/audit/logs?limit=100", headers=h["mine_manager"]).json()["items"]
    }
    assert "environmental_alert_acknowledged" in audit_actions


def test_workflow_d_compliance_inspection_and_worker_personal_tasks(demo_e2e_env):
    client = demo_e2e_env["client"]
    h = demo_e2e_env["headers"]
    ids = demo_e2e_env["ids"]

    # 1. Compliance Officer schedules statutory inspection assigned to Site Supervisor
    sched = client.post(
        "/api/v1/inspections",
        json={
            "title": "CMR 2017 Statutory PPE & Gas Register Audit",
            "category": "operational_compliance",
            "mine_id": ids["dhn"],
            "location_id": ids["loc_s3"],
            "inspector_id": ids["users"]["site_supervisor"],
            "scheduled_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
            "checklist_items": [
                "Verify shift PPE issue logbook completeness",
                "Verify daily methane calibration register signatures",
            ],
        },
        headers=h["compliance_officer"],
    )
    assert sched.status_code == 201, sched.text
    insp_data = sched.json()
    insp_id = insp_data["id"]
    insp_code = insp_data["inspection_code"]
    chk1_id = insp_data["checklists"][0]["id"]
    chk2_id = insp_data["checklists"][1]["id"]

    # Site Supervisor received upcoming_inspection notification
    sup_notifs = client.get("/api/v1/notifications?limit=25", headers=h["site_supervisor"]).json()["items"]
    assert any(insp_code in n["title"] for n in sup_notifs)

    # 2. Site Supervisor updates checklists, logs violation finding, and completes inspection
    assert (
        client.patch(
            f"/api/v1/inspections/checklists/{chk1_id}",
            json={"status": "fail", "remarks": "Missing two contractor PPE issue signatures."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/inspections/checklists/{chk2_id}",
            json={"status": "pass", "remarks": "Methane register signed."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    fnd = client.post(
        f"/api/v1/inspections/{insp_id}/findings",
        json={
            "title": "Incomplete shift contractor PPE register entries",
            "description": "Two contractors lacked signed reflective vest issuance entries.",
            "severity": "high",
            "is_violation": True,
        },
        headers=h["site_supervisor"],
    )
    assert fnd.status_code == 201, fnd.text

    comp = client.post(
        f"/api/v1/inspections/{insp_id}/complete",
        json={"overall_result": "violations_found", "summary_notes": "Escalated to Compliance Officer."},
        headers=h["site_supervisor"],
    )
    assert comp.status_code == 200, comp.text
    assert comp.json()["status"] == "completed"

    # Compliance Officer received inspection_completed notification
    cmp_notifs = client.get("/api/v1/notifications?limit=25", headers=h["compliance_officer"]).json()["items"]
    assert any(insp_code in n["title"] for n in cmp_notifs)

    # 3. Compliance Officer assigns Corrective Action linked to non-compliant record -> Supervisor submits -> Compliance Officer verifies & updates record
    ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Complete missing contractor PPE issuance register and upload copy",
            "description": "Obtain missing signatures and re-audit shift issue ledger.",
            "source_type": "compliance",
            "compliance_record_id": ids["comp_noncomp_dhn"],
            "mine_id": ids["dhn"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "high",
            "due_date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        },
        headers=h["compliance_officer"],
    )
    assert ca.status_code == 201, ca.text
    ca_id = ca.json()["id"]

    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/progress",
            json={"status": "evidence_submitted", "notes": "Signed PPE register scanned and uploaded."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/verify",
            json={"approved": True, "verification_notes": "Statutory PPE register verified complete."},
            headers=h["compliance_officer"],
        ).status_code
        == 200
    )
    rev_comp = client.post(
        f"/api/v1/compliance/records/{ids['comp_noncomp_dhn']}/review",
        json={"status": "compliant", "remarks": "Restored to compliant after CA closure."},
        headers=h["compliance_officer"],
    )
    assert rev_comp.status_code == 200, rev_comp.text
    assert rev_comp.json()["status"] == "compliant"

    # 4. Worker personally assigned tasks isolation & progress submission
    wrk_cas = client.get("/api/v1/corrective-actions", headers=h["worker"]).json()["items"]
    assert len(wrk_cas) == 4
    assert all(c["assigned_to"] == ids["users"]["worker"] for c in wrk_cas)

    # Worker can update their own task
    w_prog = client.post(
        f"/api/v1/corrective-actions/{ids['ca_worker_open']}/progress",
        json={"status": "evidence_submitted", "notes": "Cleared standing water and placed anti-slip mats."},
        headers=h["worker"],
    )
    assert w_prog.status_code == 200, w_prog.text
    assert w_prog.json()["status"] == "evidence_submitted"

    # Worker CANNOT update Site Supervisor's task OR verify their own task
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ids['ca_sup_open']}/progress",
            json={"status": "in_progress", "notes": "Unauthorized cross-user update"},
            headers=h["worker"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ids['ca_worker_open']}/verify",
            json={"approved": True},
            headers=h["worker"],
        ).status_code
        == 403
    )
