"""Phase 1 tests: Backend operational configuration (mines, departments, locations, users, workforce)."""

import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.core.seed import seed_rbac
from app.main import app
from app.models import AuditLog, User, UserRole, Worker


@pytest.fixture()
def cfg_env(tmp_path):
    db_file = tmp_path / "op_config.db"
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
        sa = User(
            email="superadmin@config.example.com",
            password_hash=hash_password("SuperPass!123"),
            full_name="Config Super Admin",
            employee_code="EMP-SA-001",
            status="active",
            is_verified=True,
        )
        db.add(sa)
        db.flush()
        db.add(UserRole(user_id=sa.id, role_id=role_map["super_admin"].id, assigned_by=sa.id))
        db.commit()
        sa_id = str(sa.id)

    app.dependency_overrides[get_db] = _override_get_db
    sa_headers = {"Authorization": f"Bearer {create_access_token(sa_id, ['super_admin'])}"}

    with TestClient(app) as client:
        yield {"client": client, "sa_headers": sa_headers, "SessionLocal": SessionLocal}

    app.dependency_overrides.clear()
    engine.dispose()


def test_full_super_admin_operational_configuration_workflow(cfg_env):
    client = cfg_env["client"]
    h = cfg_env["sa_headers"]

    # 1. Mine management (create, duplicate check, invalid type, edit/deactivate/reactivate)
    m1 = client.post(
        "/api/v1/admin/mines",
        json={
            "code": "jh-ug-01",
            "name": "Jharia Underground Unit 1",
            "mine_type": "underground",
            "state": "Jharkhand",
            "district": "Dhanbad",
            "license_number": "DGMS-JH-2026-01",
        },
        headers=h,
    )
    assert m1.status_code == 201, m1.text
    m1_id = m1.json()["id"]
    assert m1.json()["code"] == "JH-UG-01"
    assert m1.json()["is_demo"] is False

    # Duplicate mine code -> 409
    assert (
        client.post(
            "/api/v1/admin/mines",
            json={"code": "JH-UG-01", "name": "Dup", "mine_type": "mixed", "state": "Jharkhand", "district": "Dhanbad"},
            headers=h,
        ).status_code
        == 409
    )

    # Invalid mine_type -> 422
    assert (
        client.post(
            "/api/v1/admin/mines",
            json={"code": "BAD-01", "name": "Bad", "mine_type": "orbital", "state": "Jharkhand", "district": "Dhanbad"},
            headers=h,
        ).status_code
        == 422
    )

    m2 = client.post(
        "/api/v1/admin/mines",
        json={"code": "CG-OC-02", "name": "Korba Mixed Unit", "mine_type": "mixed", "state": "Chhattisgarh", "district": "Korba"},
        headers=h,
    )
    assert m2.status_code == 201
    m2_id = m2.json()["id"]

    m1_upd = client.patch(f"/api/v1/admin/mines/{m1_id}", json={"status": "inactive", "name": "Jharia Unit 1 Updated"}, headers=h)
    assert m1_upd.status_code == 200
    assert m1_upd.json()["status"] == "inactive"
    assert client.patch(f"/api/v1/admin/mines/{m1_id}", json={"status": "active"}, headers=h).status_code == 200

    # 2. Department management (create, FK validation, duplicate per-mine check, edit/deactivate)
    assert (
        client.post(
            "/api/v1/admin/departments",
            json={"mine_id": str(uuid.uuid4()), "code": "SAFE", "name": "Bad Mine Dept"},
            headers=h,
        ).status_code
        == 400
    )

    d1 = client.post("/api/v1/admin/departments", json={"mine_id": m1_id, "code": "safe", "name": "Mine Safety"}, headers=h)
    assert d1.status_code == 201
    d1_id = d1.json()["id"]
    assert d1.json()["code"] == "SAFE"

    # Duplicate code in same mine -> 409; same code in Mine 2 -> 201
    assert client.post("/api/v1/admin/departments", json={"mine_id": m1_id, "code": "SAFE", "name": "Dup"}, headers=h).status_code == 409
    d2 = client.post("/api/v1/admin/departments", json={"mine_id": m2_id, "code": "SAFE", "name": "Mine 2 Safety"}, headers=h)
    assert d2.status_code == 201
    d2_id = d2.json()["id"]

    d1_ops = client.post("/api/v1/admin/departments", json={"mine_id": m1_id, "code": "OPS", "name": "Extraction Ops"}, headers=h)
    assert d1_ops.status_code == 201
    d1_ops_id = d1_ops.json()["id"]

    # Rename conflict -> 409; valid update & deactivate -> 200
    assert client.patch(f"/api/v1/admin/departments/{d1_ops_id}", json={"code": "SAFE"}, headers=h).status_code == 409
    assert client.patch(f"/api/v1/admin/departments/{d1_ops_id}", json={"is_active": False}, headers=h).json()["is_active"] is False
    assert client.patch(f"/api/v1/admin/departments/{d1_ops_id}", json={"is_active": True}, headers=h).json()["is_active"] is True

    # 3. Location / Zone management (mine+dept consistency, duplicate code, edit)
    assert (
        client.post(
            "/api/v1/admin/locations",
            json={"mine_id": m1_id, "department_id": d2_id, "code": "SEC-A", "name": "Mismatched Zone"},
            headers=h,
        ).status_code
        == 400
    )

    loc1 = client.post(
        "/api/v1/admin/locations",
        json={
            "mine_id": m1_id,
            "department_id": d1_ops_id,
            "code": "seam-3a",
            "name": "Underground Section A",
            "zone_type": "extraction",
            "depth_level_m": 220,
            "risk_classification": "high",
        },
        headers=h,
    )
    assert loc1.status_code == 201
    loc1_id = loc1.json()["id"]
    assert loc1.json()["code"] == "SEAM-3A"

    assert (
        client.post(
            "/api/v1/admin/locations",
            json={"mine_id": m1_id, "code": "SEAM-3A", "name": "Dup Loc"},
            headers=h,
        ).status_code
        == 409
    )

    loc2 = client.post(
        "/api/v1/admin/locations",
        json={"mine_id": m2_id, "department_id": d2_id, "code": "SURF-1", "name": "Mine 2 Surface"},
        headers=h,
    )
    assert loc2.status_code == 201
    loc2_id = loc2.json()["id"]

    assert (
        client.patch(
            f"/api/v1/admin/locations/{loc1_id}",
            json={"risk_classification": "critical", "department_id": d1_id},
            headers=h,
        ).json()["risk_classification"]
        == "critical"
    )
    # Cross-mine department on location update -> 400
    assert client.patch(f"/api/v1/admin/locations/{loc1_id}", json={"department_id": d2_id}, headers=h).status_code == 400

    # 4. Operational User creation & RBAC/org consistency
    # Missing mine_id or department_id for operational role -> 400
    assert (
        client.post(
            "/api/v1/admin/users",
            json={
                "email": "nomine@example.com",
                "password": "UserPass!123",
                "full_name": "No Mine Officer",
                "role_codes": ["safety_officer"],
            },
            headers=h,
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/admin/users",
            json={
                "email": "nodept@example.com",
                "password": "UserPass!123",
                "full_name": "No Dept Officer",
                "mine_id": m1_id,
                "role_codes": ["safety_officer"],
            },
            headers=h,
        ).status_code
        == 400
    )
    # Cross-mine department or location -> 400
    assert (
        client.post(
            "/api/v1/admin/users",
            json={
                "email": "baddept@example.com",
                "password": "UserPass!123",
                "full_name": "Bad Dept Officer",
                "mine_id": m1_id,
                "department_id": d2_id,
                "role_codes": ["safety_officer"],
            },
            headers=h,
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/admin/users",
            json={
                "email": "badloc@example.com",
                "password": "UserPass!123",
                "full_name": "Bad Loc Officer",
                "mine_id": m1_id,
                "department_id": d1_id,
                "assigned_location_id": loc2_id,
                "role_codes": ["safety_officer"],
            },
            headers=h,
        ).status_code
        == 400
    )

    # Valid operational manager & worker login account (kept separate from Worker profiles)
    u_mgr = client.post(
        "/api/v1/admin/users",
        json={
            "email": "manager1@example.com",
            "password": "UserPass!123",
            "full_name": "Mine 1 Manager",
            "employee_code": "EMP-MGR-01",
            "mine_id": m1_id,
            "department_id": d1_id,
            "assigned_location_id": loc1_id,
            "role_codes": ["mine_manager"],
        },
        headers=h,
    )
    assert u_mgr.status_code == 201, u_mgr.text
    assert u_mgr.json()["location_name"] == "Underground Section A"
    mgr_id = u_mgr.json()["id"]

    # Duplicate employee_code -> 409
    assert (
        client.post(
            "/api/v1/admin/users",
            json={
                "email": "other@example.com",
                "password": "UserPass!123",
                "full_name": "Dup Emp Code",
                "employee_code": "EMP-MGR-01",
                "mine_id": m1_id,
                "department_id": d1_id,
                "role_codes": ["safety_officer"],
            },
            headers=h,
        ).status_code
        == 409
    )

    u_wrk = client.post(
        "/api/v1/admin/users",
        json={
            "email": "worker1@example.com",
            "password": "UserPass!123",
            "full_name": "Worker With Login",
            "employee_code": "EMP-WRK-01",
            "mine_id": m1_id,
            "department_id": d1_ops_id,
            "role_codes": ["worker"],
        },
        headers=h,
    )
    assert u_wrk.status_code == 201
    u_wrk_id = u_wrk.json()["id"]

    # Verify creating a worker User via /admin/users does NOT forcibly create a Worker profile
    with cfg_env["SessionLocal"]() as db:
        assert db.scalars(select(Worker)).all() == []

    # Non-super-admin cannot access admin org configuration endpoints
    mgr_headers = {"Authorization": f"Bearer {create_access_token(mgr_id, ['mine_manager'])}"}
    assert client.post("/api/v1/admin/mines", json={"code": "X", "name": "X", "mine_type": "underground", "state": "JH", "district": "DH"}, headers=mgr_headers).status_code == 403
    assert client.patch(f"/api/v1/admin/mines/{m1_id}", json={"status": "inactive"}, headers=mgr_headers).status_code == 403
    assert client.post("/api/v1/admin/departments", json={"mine_id": m1_id, "code": "X", "name": "X"}, headers=mgr_headers).status_code == 403
    assert client.post("/api/v1/admin/locations", json={"mine_id": m1_id, "code": "X", "name": "X"}, headers=mgr_headers).status_code == 403

    # 5. Workforce profiles (both standalone without login account AND optionally linked to a User)
    w_no_login = client.post(
        "/api/v1/workforce",
        json={
            "employee_id": "WRK-STANDALONE-01",
            "full_name": "Underground Miner (No App Login)",
            "designation": "Roof Bolter",
            "shift": "day",
            "mine_id": m1_id,
            "department_id": d1_ops_id,
            "location_id": loc1_id,
            "emergency_contact": "Family +91-9000011111",
            "safety_training_valid_until": "2027-06-30",
            "medical_fitness_status": "fit",
        },
        headers=h,
    )
    assert w_no_login.status_code == 201, w_no_login.text
    assert w_no_login.json()["user_id"] is None
    w1_id = w_no_login.json()["id"]

    w_linked = client.post(
        "/api/v1/workforce",
        json={
            "user_id": u_wrk_id,
            "employee_id": "WRK-LINKED-02",
            "full_name": "Worker With Login",
            "designation": "Conveyor Operator",
            "shift": "evening",
            "mine_id": m1_id,
            "department_id": d1_ops_id,
            "location_id": loc1_id,
        },
        headers=h,
    )
    assert w_linked.status_code == 201
    assert w_linked.json()["user_id"] == u_wrk_id

    # Linking same user_id to a second Worker -> 409
    assert (
        client.post(
            "/api/v1/workforce",
            json={
                "user_id": u_wrk_id,
                "employee_id": "WRK-DUP-LINK",
                "full_name": "Dup Link",
                "designation": "Op",
                "shift": "day",
                "mine_id": m1_id,
                "department_id": d1_ops_id,
            },
            headers=h,
        ).status_code
        == 409
    )

    # Cross-mine department on worker -> 400
    assert (
        client.post(
            "/api/v1/workforce",
            json={
                "employee_id": "WRK-BAD-DEPT",
                "full_name": "Bad Dept",
                "designation": "Op",
                "shift": "day",
                "mine_id": m1_id,
                "department_id": d2_id,
            },
            headers=h,
        ).status_code
        == 400
    )

    # Update worker profile + filter workforce directory
    w_upd = client.patch(
        f"/api/v1/workforce/{w1_id}",
        json={"shift": "night", "medical_fitness_status": "restricted", "status": "on_leave"},
        headers=h,
    )
    assert w_upd.status_code == 200
    assert w_upd.json()["shift"] == "night"
    assert w_upd.json()["status"] == "on_leave"

    # Explicit null clears optional worker fields (e.g., unlink user_id, clear location_id)
    w_linked_id = w_linked.json()["id"]
    w_unlink = client.patch(
        f"/api/v1/workforce/{w_linked_id}",
        json={"user_id": None, "location_id": None},
        headers=h,
    )
    assert w_unlink.status_code == 200
    assert w_unlink.json()["user_id"] is None
    assert w_unlink.json()["location_id"] is None

    # Explicit null clears optional assigned_location_id when moving user to another mine
    u_move = client.patch(
        f"/api/v1/admin/users/{mgr_id}",
        json={"mine_id": m2_id, "department_id": d2_id, "assigned_location_id": None},
        headers=h,
    )
    assert u_move.status_code == 200, u_move.text
    assert u_move.json()["mine_id"] == m2_id
    assert u_move.json()["assigned_location_id"] is None
    # Restore mgr to m1 so cross-mine workforce assertion below tests m2 isolation
    assert (
        client.patch(
            f"/api/v1/admin/users/{mgr_id}",
            json={"mine_id": m1_id, "department_id": d1_id, "assigned_location_id": loc1_id},
            headers=h,
        ).status_code
        == 200
    )

    filtered = client.get(f"/api/v1/workforce?mine_id={m1_id}&department_id={d1_ops_id}&shift=night", headers=h)
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == w1_id

    # Cross-mine workforce query blocked for mine_manager
    assert client.get(f"/api/v1/workforce?mine_id={m2_id}", headers=mgr_headers).status_code == 403

    # Public worker registration rejects cross-mine department_id
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": "crossdept.worker@example.com",
                "password": "WorkerPass!123",
                "full_name": "Cross Dept Worker",
                "mine_id": m1_id,
                "department_id": d2_id,
            },
        ).status_code
        == 400
    )

    # Verify audit logs recorded for all administrative operations
    with cfg_env["SessionLocal"]() as db:
        actions = set(db.scalars(select(AuditLog.action)).all())
        expected_actions = {
            "mine_created",
            "mine_updated",
            "department_created",
            "department_updated",
            "location_created",
            "location_updated",
            "admin_user_created",
            "worker_created",
            "worker_updated",
        }
        assert expected_actions.issubset(actions)
