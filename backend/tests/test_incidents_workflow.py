"""Automated tests for Phase 3 Incident Management lifecycle, attachments, and linked corrective actions."""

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
    Department,
    Mine,
    MineLocation,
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
def inc_env(tmp_path, monkeypatch):
    db_file = tmp_path / "incidents_workflow.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(storage_service, "root", tmp_path / "storage")
    storage_service.root.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="INC-M1", name="Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="INC-M2", name="Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="SAFE", name="Mine Safety")
        d2 = Department(mine_id=m2.id, code="OPS", name="Mine Two Ops")
        db.add_all([d1, d2])
        db.flush()

        l1 = MineLocation(mine_id=m1.id, department_id=d1.id, code="S4-EAST", name="Seam 4 East Face", zone_type="extraction", risk_classification="high")
        l2 = MineLocation(mine_id=m2.id, department_id=d2.id, code="PIT-N", name="North Bench", zone_type="extraction", risk_classification="medium")
        db.add_all([l1, l2])
        db.flush()

        pw = hash_password("TestPass!2026")

        def make_user(email, name, emp, role_code, mine_id=None, dept_id=None, loc_id=None):
            u = User(
                email=email,
                password_hash=pw,
                full_name=name,
                employee_code=emp,
                status="active",
                is_verified=True,
                mine_id=mine_id,
                department_id=dept_id,
                assigned_location_id=loc_id,
            )
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[role_code].id))
            return u

        users = {
            "super_admin": make_user("sa@example.com", "Super Admin", "EMP-SA", "super_admin"),
            "mine_manager": make_user("mgr@example.com", "Mine Manager", "EMP-MGR", "mine_manager", m1.id, d1.id),
            "safety_officer": make_user("safe@example.com", "Safety Officer", "EMP-SAF", "safety_officer", m1.id, d1.id),
            "environmental_officer": make_user("env@example.com", "Env Officer", "EMP-ENV", "environmental_officer", m1.id, d1.id),
            "site_supervisor": make_user("sup@example.com", "Site Supervisor", "EMP-SUP", "site_supervisor", m1.id, d1.id, l1.id),
            "worker": make_user("wrk@example.com", "Miner One", "EMP-WRK", "worker", m1.id, d1.id, l1.id),
            "mine2_safety": make_user("safe2@example.com", "Mine 2 Safety", "EMP-S2", "safety_officer", m2.id, d2.id),
        }
        db.commit()

        headers = {
            key: {"Authorization": f"Bearer {create_access_token(str(u.id), [key if key != 'mine2_safety' else 'safety_officer'])}"}
            for key, u in users.items()
        }
        ids = {
            "m1": str(m1.id),
            "m2": str(m2.id),
            "d1": str(d1.id),
            "d2": str(d2.id),
            "l1": str(l1.id),
            "l2": str(l2.id),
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


def test_incident_categories_attachments_notes_ca_and_lifecycle(inc_env):
    client = inc_env["client"]
    h = inc_env["headers"]
    ids = inc_env["ids"]

    # 1. Stage an attachment as worker before reporting incident
    upload_res = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "incident"},
        files={"file": ("roof_crack.jpg", b"\xff\xd8\xff\xe0fake-jpeg-data", "image/jpeg")},
        headers=h["worker"],
    )
    assert upload_res.status_code == 201, upload_res.text
    staged_att_id = upload_res.json()["id"]

    # Invalid category rejected
    assert (
        client.post(
            "/api/v1/incidents",
            json={
                "title": "Invalid Cat",
                "description": "Testing invalid category pattern",
                "category": "not_a_category",
                "mine_id": ids["m1"],
            },
            headers=h["worker"],
        ).status_code
        == 422
    )

    # Cross-mine department rejected on creation
    assert (
        client.post(
            "/api/v1/incidents",
            json={
                "title": "Cross Mine Dept",
                "description": "Department belongs to Mine 2",
                "category": "roof_fall_risk",
                "mine_id": ids["m1"],
                "department_id": ids["d2"],
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # Create incident with new mining category (gas_exposure) + staged attachment
    create_res = client.post(
        "/api/v1/incidents",
        json={
            "title": "Elevated Methane Pocket Near Seam 4 East",
            "description": "Portable methanometer spiked during morning advance check near auxiliary duct.",
            "category": "gas_exposure",
            "severity": "critical",
            "priority": "urgent",
            "mine_id": ids["m1"],
            "department_id": ids["d1"],
            "location_id": ids["l1"],
            "attachment_ids": [staged_att_id],
        },
        headers=h["worker"],
    )
    assert create_res.status_code == 201, create_res.text
    inc = create_res.json()
    inc_id = inc["id"]
    assert inc["category"] == "gas_exposure"
    assert len(inc["attachments"]) == 1
    assert inc["attachments"][0]["id"] == staged_att_id
    assert inc["attachments"][0]["original_filename"] == "roof_crack.jpg"

    # Verify environmental_officer, safety_officer, and mine_manager were notified for gas_exposure
    with inc_env["SessionLocal"]() as db:
        notified_ids = {
            str(n.user_id)
            for n in db.scalars(select(Notification).where(Notification.entity_id == inc_id)).all()
        }
        assert ids["users"]["safety_officer"] in notified_ids
        assert ids["users"]["mine_manager"] in notified_ids
        assert ids["users"]["environmental_officer"] in notified_ids

    # 2. Direct attachment upload onto existing incident + download authorization
    upload2 = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "incident", "entity_id": inc_id},
        files={"file": ("gas_log.pdf", b"%PDF-1.4 mock-report", "application/pdf")},
        headers=h["safety_officer"],
    )
    assert upload2.status_code == 201, upload2.text
    att2_id = upload2.json()["id"]

    # Mine 2 officer blocked from attaching to or downloading Mine 1 incident evidence
    assert (
        client.post(
            "/api/v1/files/upload",
            data={"entity_type": "incident", "entity_id": inc_id},
            files={"file": ("bad.txt", b"unauthorized", "text/plain")},
            headers=h["mine2_safety"],
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/files/{att2_id}/download", headers=h["mine2_safety"]).status_code == 403
    assert client.get(f"/api/v1/files/{att2_id}/download", headers=h["safety_officer"]).status_code == 200

    # 3. Investigation notes & granular edit RBAC
    # Environmental officer (incidents:investigate, NO incidents:edit) can save investigation_notes, not severity
    assert (
        client.patch(
            f"/api/v1/incidents/{inc_id}",
            json={"severity": "low"},
            headers=h["environmental_officer"],
        ).status_code
        == 403
    )
    env_notes = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={
            "investigation_notes": "Auxiliary fan brattice cloth found torn; methane localized to face rib.",
            "resolution_summary": "Temporary ventilation restoration underway.",
        },
        headers=h["environmental_officer"],
    )
    assert env_notes.status_code == 200, env_notes.text
    assert "brattice cloth" in env_notes.json()["investigation_notes"]

    # Site supervisor (incidents:edit, NO incidents:investigate) cannot save investigation_notes, can edit category
    assert (
        client.patch(
            f"/api/v1/incidents/{inc_id}",
            json={"investigation_notes": "Should fail"},
            headers=h["site_supervisor"],
        ).status_code
        == 403
    )
    sup_edit = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={"category": "roof_fall_risk"},
        headers=h["site_supervisor"],
    )
    assert sup_edit.status_code == 200
    assert sup_edit.json()["category"] == "roof_fall_risk"

    # Worker cannot patch incident
    assert client.patch(f"/api/v1/incidents/{inc_id}", json={"severity": "low"}, headers=h["worker"]).status_code == 403

    # 4. Assignment rejects cross-mine user, succeeds for same-mine supervisor
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/assign",
            json={"assigned_to": ids["users"]["mine2_safety"]},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
    asgn = client.post(
        f"/api/v1/incidents/{inc_id}/assign",
        json={"assigned_to": ids["users"]["site_supervisor"], "assignment_role": "supervisor"},
        headers=h["safety_officer"],
    )
    assert asgn.status_code == 200
    assert asgn.json()["status"] == "assigned"

    # 5. Create linked corrective action -> auto-moves incident to action_required & surfaces in incident detail
    due = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    ca_res = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Replace Torn Ventilation Brattice & Re-test CH4",
            "description": "Install compliant brattice partition and verify CH4 < 0.5%.",
            "source_type": "incident",
            "incident_id": inc_id,
            "mine_id": ids["m1"],
            "department_id": ids["d1"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "urgent",
            "due_date": due,
        },
        headers=h["safety_officer"],
    )
    assert ca_res.status_code == 201, ca_res.text

    # Search by description + category filter + cross-mine query guard
    fetched = client.get(
        f"/api/v1/incidents?category=roof_fall_risk&search=methanometer",
        headers=h["safety_officer"],
    )
    assert fetched.status_code == 200
    assert fetched.json()["total"] == 1
    item = fetched.json()["items"][0]
    assert item["status"] == "action_required"
    assert len(item["attachments"]) == 2
    assert len(item["linked_corrective_actions"]) == 1
    assert item["linked_corrective_actions"][0]["action_code"] == ca_res.json()["action_code"]

    assert client.get(f"/api/v1/incidents?mine_id={ids['m2']}", headers=h["safety_officer"]).status_code == 403

    # 6. Complete lifecycle transitions & verify closed immutability
    # Invalid jump directly to closed from action_required -> 400
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "closed"},
            headers=h["mine_manager"],
        ).status_code
        == 400
    )

    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "pending_verification", "notes": "Brattice replaced and verified."},
            headers=h["site_supervisor"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "resolved", "notes": "CH4 verified at 0.2% across 3 readings."},
            headers=h["safety_officer"],
        ).status_code
        == 200
    )
    closed = client.post(
        f"/api/v1/incidents/{inc_id}/transition",
        json={"new_status": "closed", "notes": "Signed off by Mine Manager."},
        headers=h["mine_manager"],
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_at"] is not None

    # Closed incident is immutable (cannot edit, reassign, transition, attach, or add CA)
    assert client.patch(f"/api/v1/incidents/{inc_id}", json={"priority": "low"}, headers=h["safety_officer"]).status_code == 400
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/assign",
            json={"assigned_to": ids["users"]["site_supervisor"]},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/transition",
            json={"new_status": "action_required"},
            headers=h["mine_manager"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/files/upload",
            data={"entity_type": "incident", "entity_id": inc_id},
            files={"file": ("late.txt", b"too late", "text/plain")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/corrective-actions",
            json={
                "title": "Late CA",
                "description": "Should fail on closed incident",
                "source_type": "incident",
                "incident_id": inc_id,
                "mine_id": ids["m1"],
                "assigned_to": ids["users"]["site_supervisor"],
                "due_date": due,
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
