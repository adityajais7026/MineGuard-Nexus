"""Automated tests for Phase 7 Corrective Action Management & Separation of Duties."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import (
    AuditLog,
    Department,
    Incident,
    Mine,
    Notification,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.services.storage_service import storage_service


def _seed_rbac(db):
    perms = {}
    for p in PERMISSION_DEFINITIONS:
        row = Permission(code=p["code"], name=p["name"], module=p["module"])
        db.add(row)
        db.flush()
        perms[p["code"]] = row
    roles = {}
    for r in ROLE_DEFINITIONS:
        row = Role(code=r["code"], name=r["name"], description=r["description"])
        db.add(row)
        db.flush()
        roles[r["code"]] = row
        for perm_code in ROLE_PERMISSION_MAP[r["code"]]:
            db.add(RolePermission(role_id=row.id, permission_id=perms[perm_code].id))
    db.flush()
    return roles


@pytest.fixture()
def ca_env(tmp_path, monkeypatch):
    db_file = tmp_path / "corrective_actions.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(storage_service, "root", tmp_path / "storage")
    storage_service.root.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="CA-M1", name="CA Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="CA-M2", name="CA Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="SAFE", name="Safety Dept")
        d2 = Department(mine_id=m2.id, code="OPS2", name="Mine Two Ops")
        db.add_all([d1, d2])
        db.flush()

        pw = hash_password("TestPass!2026")

        def make_user(email, name, emp, role_code, mine_id=None, dept_id=None):
            u = User(
                email=email,
                password_hash=pw,
                full_name=name,
                employee_code=emp,
                status="active",
                is_verified=True,
                mine_id=mine_id,
                department_id=dept_id,
            )
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[role_code].id))
            return u

        users = {
            "super_admin": make_user("sa@example.com", "Super Admin", "EMP-SA", "super_admin"),
            "mine_manager": make_user("mgr@example.com", "Mine Manager", "EMP-MGR", "mine_manager", m1.id, d1.id),
            "safety_officer": make_user("safe@example.com", "Safety Officer", "EMP-SAF", "safety_officer", m1.id, d1.id),
            "site_supervisor": make_user("sup@example.com", "Site Supervisor", "EMP-SUP", "site_supervisor", m1.id, d1.id),
        }
        inc = Incident(
            incident_number="INC-CA-001",
            title="Damaged Haulage Guardrail",
            description="Guardrail bent near incline belt transfer point.",
            category="equipment_hazard",
            severity="high",
            priority="high",
            status="investigation",
            mine_id=m1.id,
            department_id=d1.id,
            reported_by=users["safety_officer"].id,
        )
        db.add(inc)
        db.commit()

        headers = {
            key: {"Authorization": f"Bearer {create_access_token(str(u.id), [key])}"}
            for key, u in users.items()
        }
        ids = {
            "m1": str(m1.id),
            "m2": str(m2.id),
            "d1": str(d1.id),
            "d2": str(d2.id),
            "inc": str(inc.id),
            "users": {k: str(v.id) for k, v in users.items()},
        }

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield {"client": TestClient(app), "headers": headers, "ids": ids, "SessionLocal": SessionLocal}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_corrective_action_separation_of_duties_lifecycle_and_escalation(ca_env):
    client = ca_env["client"]
    h = ca_env["headers"]
    ids = ca_env["ids"]

    future_due = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    past_due = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()

    # Cross-mine department rejected
    assert (
        client.post(
            "/api/v1/corrective-actions",
            json={
                "title": "Bad Dept CA",
                "description": "Dept from Mine 2",
                "source_type": "incident",
                "mine_id": ids["m1"],
                "department_id": ids["d2"],
                "assigned_to": ids["users"]["site_supervisor"],
                "due_date": future_due,
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # 1. Safety officer creates CA linked to Incident -> assigned to site_supervisor
    ca_res = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Fabricate & Bolt Replacement Belt Guardrail",
            "description": "Replace damaged steel guardrail and verify clearance.",
            "source_type": "incident",
            "incident_id": ids["inc"],
            "mine_id": ids["m1"],
            "department_id": ids["d1"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "high",
            "due_date": future_due,
        },
        headers=h["safety_officer"],
    )
    assert ca_res.status_code == 201, ca_res.text
    ca_id = ca_res.json()["id"]
    assert ca_res.json()["incident_number"] == "INC-CA-001"

    # Log in_progress first; cannot approve before evidence_submitted -> 400
    prog1 = client.post(
        f"/api/v1/corrective-actions/{ca_id}/progress",
        json={"status": "in_progress", "notes": "Welding new guardrail brackets."},
        headers=h["site_supervisor"],
    )
    assert prog1.status_code == 200
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/verify",
            json={"approved": True, "verification_notes": "Premature approval"},
            headers=h["mine_manager"],
        ).status_code
        == 400
    )

    # Upload evidence file & submit completion evidence
    up = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "corrective_action", "entity_id": ca_id},
        files={"file": ("guardrail_fixed.jpg", b"\xff\xd8\xff\xe0fixed-photo", "image/jpeg")},
        headers=h["site_supervisor"],
    )
    assert up.status_code == 201
    att_id = up.json()["id"]

    prog2 = client.post(
        f"/api/v1/corrective-actions/{ca_id}/progress",
        json={
            "status": "evidence_submitted",
            "notes": "Guardrail installed and bolted securely.",
            "attachment_id": att_id,
        },
        headers=h["site_supervisor"],
    )
    assert prog2.status_code == 200
    assert prog2.json()["status"] == "evidence_submitted"

    # Return for rework by Mine Manager -> moves back to in_progress
    rework = client.post(
        f"/api/v1/corrective-actions/{ca_id}/verify",
        json={"approved": False, "verification_notes": "Add reflective safety striping."},
        headers=h["mine_manager"],
    )
    assert rework.status_code == 200
    assert rework.json()["status"] == "in_progress"

    # Resubmit evidence -> Independent Mine Manager verifies & closes
    assert (
        client.post(
            f"/api/v1/corrective-actions/{ca_id}/progress",
            json={"status": "evidence_submitted", "notes": "Reflective safety striping applied."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    verified = client.post(
        f"/api/v1/corrective-actions/{ca_id}/verify",
        json={"approved": True, "verification_notes": "Physically inspected and cleared."},
        headers=h["mine_manager"],
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "closed"
    assert verified.json()["verifier_name"] == "Mine Manager"

    # 2. Separation of Duties:
    # (a) Assigned officer (safety_officer) CANNOT verify their own assigned action -> 403
    self_ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Update Emergency Gas Evacuation Map",
            "description": "Post updated seam map at shaft station.",
            "source_type": "inspection",
            "mine_id": ids["m1"],
            "assigned_to": ids["users"]["safety_officer"],
            "priority": "medium",
            "due_date": future_due,
        },
        headers=h["super_admin"],
    )
    assert self_ca.status_code == 201
    self_ca_id = self_ca.json()["id"]

    # Super Admin submits evidence on behalf of workflow -> BOTH safety_officer (assignee) AND super_admin (evidence submitter) are blocked from verifying!
    assert (
        client.post(
            f"/api/v1/corrective-actions/{self_ca_id}/progress",
            json={"status": "evidence_submitted", "notes": "Map posted and photographed."},
            headers=h["super_admin"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{self_ca_id}/verify",
            json={"approved": True},
            headers=h["safety_officer"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/corrective-actions/{self_ca_id}/verify",
            json={"approved": True},
            headers=h["super_admin"],
        ).status_code
        == 403
    )
    # Independent Mine Manager CAN verify & close
    assert (
        client.post(
            f"/api/v1/corrective-actions/{self_ca_id}/verify",
            json={"approved": True, "verification_notes": "Independently verified by Mine Manager."},
            headers=h["mine_manager"],
        ).status_code
        == 200
    )

    # 3. Overdue action filtering, escalation & audit log
    overdue_ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Overdue Dust Suppression Spray Maintenance",
            "description": "Repair water spray nozzles on crusher hopper.",
            "source_type": "environmental",
            "mine_id": ids["m1"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "urgent",
            "due_date": past_due,
        },
        headers=h["safety_officer"],
    )
    assert overdue_ca.status_code == 201
    overdue_id = overdue_ca.json()["id"]
    assert overdue_ca.json()["is_overdue"] is True

    overdue_list = client.get(
        "/api/v1/corrective-actions?overdue_only=true&source_type=environmental&search=crusher",
        headers=h["mine_manager"],
    )
    assert overdue_list.status_code == 200
    assert overdue_list.json()["total"] == 1
    assert overdue_list.json()["items"][0]["id"] == overdue_id

    # Cross-mine query guard
    assert client.get(f"/api/v1/corrective-actions?mine_id={ids['m2']}", headers=h["mine_manager"]).status_code == 403

    esc1 = client.post("/api/v1/corrective-actions/escalate-overdue", headers=h["mine_manager"])
    assert esc1.status_code == 200
    assert esc1.json()["escalated_count"] == 1
    # Idempotent: second escalation does not re-escalate already escalated item
    esc2 = client.post("/api/v1/corrective-actions/escalate-overdue", headers=h["mine_manager"])
    assert esc2.status_code == 200
    assert esc2.json()["escalated_count"] == 0

    with ca_env["SessionLocal"]() as db:
        actions = set(db.scalars(select(AuditLog.action)).all())
        assert "corrective_action_overdue_escalated" in actions
        notified = {
            str(n.user_id)
            for n in db.scalars(
                select(Notification).where(
                    Notification.entity_id == overdue_id,
                    Notification.event_type == "overdue_corrective_action",
                )
            ).all()
        }
        assert ids["users"]["mine_manager"] in notified
        assert ids["users"]["site_supervisor"] in notified
