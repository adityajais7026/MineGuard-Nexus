"""Automated tests for Phase 6 Statutory Compliance and Inspection Management workflows."""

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
def ci_env(tmp_path, monkeypatch):
    db_file = tmp_path / "compliance_inspections.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(storage_service, "root", tmp_path / "storage")
    storage_service.root.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="CI-M1", name="Compliance Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="CI-M2", name="Compliance Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="CMP", name="Compliance & Safety")
        d2 = Department(mine_id=m2.id, code="OPS2", name="Mine Two Ops")
        db.add_all([d1, d2])
        db.flush()

        l1 = MineLocation(mine_id=m1.id, department_id=d1.id, code="SHAFT-1", name="Shaft 1 Pit Bottom", zone_type="haulage", risk_classification="high")
        l2 = MineLocation(mine_id=m2.id, department_id=d2.id, code="PIT-2", name="Mine Two Bench", zone_type="extraction", risk_classification="medium")
        db.add_all([l1, l2])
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
            "compliance_officer": make_user("cmp@example.com", "Compliance Officer", "EMP-CMP", "compliance_officer", m1.id, d1.id),
            "site_supervisor": make_user("sup@example.com", "Site Supervisor", "EMP-SUP", "site_supervisor", m1.id, d1.id),
            "mine2_supervisor": make_user("sup2@example.com", "Mine 2 Supervisor", "EMP-SUP2", "site_supervisor", m2.id, d2.id),
        }
        db.commit()

        headers = {
            key: {"Authorization": f"Bearer {create_access_token(str(u.id), [key if key != 'mine2_supervisor' else 'site_supervisor'])}"}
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


def test_compliance_evidence_review_and_linked_ca_workflow(ci_env):
    client = ci_env["client"]
    h = ci_env["headers"]
    ids = ci_env["ids"]

    # 1. Create statutory requirement + duplicate guard
    req = client.post(
        "/api/v1/compliance/requirements",
        json={
            "code": "cmr-2017-r153",
            "title": "Monthly Ventilation Survey Register",
            "regulatory_category": "Ventilation & Gas Safety",
            "authority_reference": "Coal Mines Regulations 2017, Reg. 153",
            "description": "Maintain certified air quantity and gas survey registers across all districts.",
            "frequency": "monthly",
        },
        headers=h["compliance_officer"],
    )
    assert req.status_code == 201, req.text
    req_id = req.json()["id"]
    assert req.json()["code"] == "CMR-2017-R153"

    assert (
        client.post(
            "/api/v1/compliance/requirements",
            json={
                "code": "CMR-2017-R153",
                "title": "Duplicate",
                "regulatory_category": "Ventilation",
                "authority_reference": "CMR",
                "description": "Duplicate check",
            },
            headers=h["compliance_officer"],
        ).status_code
        == 409
    )

    # 2. Cross-mine department & officer validation on record creation
    assert (
        client.post(
            "/api/v1/compliance/records",
            json={"requirement_id": req_id, "mine_id": ids["m1"], "department_id": ids["d2"]},
            headers=h["compliance_officer"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/compliance/records",
            json={"requirement_id": req_id, "mine_id": ids["m1"], "responsible_officer_id": ids["users"]["mine2_supervisor"]},
            headers=h["compliance_officer"],
        ).status_code
        == 400
    )

    rec = client.post(
        "/api/v1/compliance/records",
        json={
            "requirement_id": req_id,
            "mine_id": ids["m1"],
            "department_id": ids["d1"],
            "responsible_officer_id": ids["users"]["site_supervisor"],
            "next_review_date": "2027-01-15",
            "expiry_date": "2027-06-30",
        },
        headers=h["compliance_officer"],
    )
    assert rec.status_code == 201, rec.text
    rec_id = rec.json()["id"]

    # 3. Upload compliance PDF & submit evidence -> transitions to under_review & visible via GET /evidence
    up = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "compliance", "entity_id": rec_id},
        files={"file": ("ventilation_survey.pdf", b"%PDF-1.4 sample-survey", "application/pdf")},
        headers=h["site_supervisor"],
    )
    assert up.status_code == 201
    att_id = up.json()["id"]

    ev = client.post(
        f"/api/v1/compliance/records/{rec_id}/evidence",
        json={
            "title": "December 2026 Ventilation Survey",
            "notes": "Signed by Ventilation Officer",
            "attachment_id": att_id,
        },
        headers=h["site_supervisor"],
    )
    assert ev.status_code == 201
    assert ev.json()["status"] == "under_review"

    ev_list = client.get(f"/api/v1/compliance/records/{rec_id}/evidence", headers=h["compliance_officer"])
    assert ev_list.status_code == 200
    assert len(ev_list.json()) == 1
    assert ev_list.json()[0]["attachment_filename"] == "ventilation_survey.pdf"
    assert client.get(f"/api/v1/files/{att_id}/download", headers=h["compliance_officer"]).status_code == 200

    # 4. Non-compliant review rejects cross-mine CA assignee, creates linked CA for same-mine assignee
    assert (
        client.post(
            f"/api/v1/compliance/records/{rec_id}/review",
            json={
                "status": "non_compliant",
                "remarks": "Missing return airway anemometer sheet.",
                "create_corrective_action": True,
                "action_assignee_id": ids["users"]["mine2_supervisor"],
            },
            headers=h["compliance_officer"],
        ).status_code
        == 400
    )

    reviewed = client.post(
        f"/api/v1/compliance/records/{rec_id}/review",
        json={
            "status": "non_compliant",
            "remarks": "Missing return airway anemometer sheet.",
            "create_corrective_action": True,
            "action_assignee_id": ids["users"]["site_supervisor"],
        },
        headers=h["compliance_officer"],
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["status"] == "non_compliant"
    assert len(reviewed.json()["linked_corrective_actions"]) == 1
    assert reviewed.json()["linked_corrective_actions"][0]["action_code"].startswith("CA-CMP-")

    # Search filter & cross-mine guard
    search_res = client.get("/api/v1/compliance/records?search=Ventilation", headers=h["compliance_officer"])
    assert search_res.status_code == 200 and search_res.json()["total"] == 1
    assert client.get(f"/api/v1/compliance/records?mine_id={ids['m2']}", headers=h["compliance_officer"]).status_code == 403


def test_inspection_custom_checklist_photo_finding_ca_and_immutability(ci_env):
    client = ci_env["client"]
    h = ci_env["headers"]
    ids = ci_env["ids"]

    sched_at = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()

    # Cross-mine inspector / location rejected
    assert (
        client.post(
            "/api/v1/inspections",
            json={
                "title": "Bad Inspector Inspection",
                "category": "workplace_safety",
                "mine_id": ids["m1"],
                "inspector_id": ids["users"]["mine2_supervisor"],
                "scheduled_at": sched_at,
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    insp = client.post(
        "/api/v1/inspections",
        json={
            "title": "Shaft 1 Flameproof & Strata Check",
            "category": "equipment_safety",
            "mine_id": ids["m1"],
            "department_id": ids["d1"],
            "location_id": ids["l1"],
            "inspector_id": ids["users"]["safety_officer"],
            "scheduled_at": sched_at,
            "checklist_items": [
                "Verify FLP switchgear seals",
                "Inspect shaft signaling interlock",
            ],
        },
        headers=h["safety_officer"],
    )
    assert insp.status_code == 201, insp.text
    insp_id = insp.json()["id"]
    assert len(insp.json()["checklists"]) == 2
    chk_id = insp.json()["checklists"][0]["id"]

    # Checklist update with remarks transitions inspection to in_progress
    chk_upd = client.patch(
        f"/api/v1/inspections/checklists/{chk_id}",
        json={"status": "fail", "remarks": "Gasket worn on panel #2"},
        headers=h["safety_officer"],
    )
    assert chk_upd.status_code == 200
    assert chk_upd.json()["remarks"] == "Gasket worn on panel #2"

    # Upload finding photo + record violation finding + auto-create CA
    photo_up = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "inspection", "entity_id": insp_id},
        files={"file": ("flp_panel.jpg", b"\xff\xd8\xff\xe0mock-jpg", "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert photo_up.status_code == 201
    photo_id = photo_up.json()["id"]

    # Missing assignee when create_corrective_action=True -> 400
    assert (
        client.post(
            f"/api/v1/inspections/{insp_id}/findings",
            json={
                "title": "Missing Assignee Finding",
                "description": "Needs assignee",
                "severity": "high",
                "create_corrective_action": True,
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    finding_res = client.post(
        f"/api/v1/inspections/{insp_id}/findings",
        json={
            "title": "Worn Flameproof Gasket on Switchgear Panel #2",
            "description": "Replace FLP gasket immediately and re-verify IP rating before energizing.",
            "severity": "critical",
            "is_violation": True,
            "photo_attachment_id": photo_id,
            "create_corrective_action": True,
            "action_assignee_id": ids["users"]["site_supervisor"],
        },
        headers=h["safety_officer"],
    )
    assert finding_res.status_code == 201, finding_res.text
    f_item = finding_res.json()["findings"][0]
    assert f_item["photo_filename"] == "flp_panel.jpg"
    assert f_item["corrective_action_code"].startswith("CA-INSP-")
    assert f_item["corrective_action_assignee"] == "Site Supervisor"

    # Complete inspection -> notifies mine_manager and locks further edits
    comp = client.post(
        f"/api/v1/inspections/{insp_id}/complete",
        json={
            "overall_result": "violations_found",
            "summary_notes": "Panel #2 isolated pending FLP gasket replacement.",
        },
        headers=h["safety_officer"],
    )
    assert comp.status_code == 200
    assert comp.json()["status"] == "completed"
    assert comp.json()["overall_result"] == "violations_found"
    assert comp.json()["completed_at"] is not None

    with ci_env["SessionLocal"]() as db:
        notified = {
            str(n.user_id)
            for n in db.scalars(select(Notification).where(Notification.entity_id == insp_id)).all()
        }
        assert ids["users"]["mine_manager"] in notified

    # Completed inspection is immutable
    assert client.patch(f"/api/v1/inspections/checklists/{chk_id}", json={"status": "pass"}, headers=h["safety_officer"]).status_code == 400
    assert (
        client.post(
            f"/api/v1/inspections/{insp_id}/findings",
            json={"title": "Late Finding", "description": "Should fail"},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/inspections/{insp_id}/complete",
            json={"overall_result": "satisfactory"},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
