"""Automated tests for Phase 8 Notifications REST API, Mine-Scoped Delivery, and Real-Time WebSockets."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.core.database import Base, get_db
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.main import app
from app.models import Department, Mine, Permission, Role, RolePermission, User, UserRole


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
def notif_env(tmp_path):
    db_file = tmp_path / "notifications.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="NF-M1", name="Notif Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="NF-M2", name="Notif Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="SAFE", name="Safety Dept")
        d2 = Department(mine_id=m2.id, code="SAFE2", name="Mine Two Safety")
        db.add_all([d1, d2])
        db.flush()

        pw = hash_password("TestPass!2026")

        def make_user(email, name, emp, role_code, mine_id=None, dept_id=None, status_val="active"):
            u = User(
                email=email,
                password_hash=pw,
                full_name=name,
                employee_code=emp,
                status=status_val,
                is_verified=True,
                mine_id=mine_id,
                department_id=dept_id,
            )
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[role_code].id))
            return u

        users = {
            "safety_m1": make_user("s1@example.com", "Mine 1 Safety", "EMP-S1", "safety_officer", m1.id, d1.id),
            "safety_m2": make_user("s2@example.com", "Mine 2 Safety", "EMP-S2", "safety_officer", m2.id, d2.id),
            "safety_unscoped": make_user("s0@example.com", "Unscoped Safety", "EMP-S0", "safety_officer", None, None),
            "worker_m1": make_user("w1@example.com", "Mine 1 Worker", "EMP-W1", "worker", m1.id, d1.id),
            "suspended": make_user("sus@example.com", "Suspended Officer", "EMP-SUS", "safety_officer", m1.id, d1.id, status_val="suspended"),
        }
        db.commit()

        tokens = {
            "safety_m1": create_access_token(str(users["safety_m1"].id), ["safety_officer"]),
            "safety_m2": create_access_token(str(users["safety_m2"].id), ["safety_officer"]),
            "safety_unscoped": create_access_token(str(users["safety_unscoped"].id), ["safety_officer"]),
            "worker_m1": create_access_token(str(users["worker_m1"].id), ["worker"]),
            "suspended": create_access_token(str(users["suspended"].id), ["safety_officer"]),
            "refresh_m1": create_refresh_token(str(users["safety_m1"].id))[0],
        }
        ids = {
            "m1": str(m1.id),
            "d1": str(d1.id),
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
        yield {"client": TestClient(app), "tokens": tokens, "ids": ids}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_websocket_auth_ping_realtime_push_and_mine_scoping(notif_env):
    client = notif_env["client"]
    t = notif_env["tokens"]
    ids = notif_env["ids"]

    # 1. Invalid token, refresh token, and suspended account rejected on WebSocket
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws/notifications?token=invalid.jwt.token") as ws:
            ws.receive_text()

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/notifications?token={t['refresh_m1']}") as ws:
            ws.receive_text()

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/ws/notifications?token={t['suspended']}") as ws:
            ws.receive_text()

    # 2. Active Mine 1 Safety Officer connects, receives handshake, exchanges ping/pong, and receives live incident alert
    with client.websocket_connect(f"/api/v1/ws/notifications?token={t['safety_m1']}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "connected"
        assert hello["user_id"] == ids["users"]["safety_m1"]

        ws.send_text("ping")
        pong = json.loads(ws.receive_text())
        assert pong["type"] == "pong"

        # Worker reports critical incident in Mine 1 -> triggers real-time WS push to Mine 1 safety_officer
        res = client.post(
            "/api/v1/incidents",
            json={
                "title": "Critical Electrical Arc Flash Hazard",
                "description": "Exposed feeder cable sparking at main gate transformer.",
                "category": "electrical_hazard",
                "severity": "critical",
                "priority": "urgent",
                "mine_id": ids["m1"],
                "department_id": ids["d1"],
            },
            headers={"Authorization": f"Bearer {t['worker_m1']}"},
        )
        assert res.status_code == 201, res.text

        pushed = json.loads(ws.receive_text())
        assert pushed["type"] == "notification"
        assert pushed["data"]["priority"] == "critical"
        assert pushed["data"]["entity_type"] == "incident"
        notif_id = pushed["data"]["id"]

    # 3. Verify strict mine-scoped notification delivery (Mine 2 & unscoped operational user get ZERO)
    m2_list = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {t['safety_m2']}"},
    ).json()
    assert m2_list["total"] == 0
    assert m2_list["unread_count"] == 0

    unscoped_list = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {t['safety_unscoped']}"},
    ).json()
    assert unscoped_list["total"] == 0

    # 4. REST filters, isolation on mark-read, and read-all
    s1_headers = {"Authorization": f"Bearer {t['safety_m1']}"}
    crit_only = client.get("/api/v1/notifications?unread_only=true&priority=critical", headers=s1_headers).json()
    assert crit_only["total"] == 1
    assert crit_only["unread_count"] == 1

    # Another user cannot mark Mine 1 officer's notification read -> 404
    assert (
        client.post(
            f"/api/v1/notifications/{notif_id}/read",
            headers={"Authorization": f"Bearer {t['safety_m2']}"},
        ).status_code
        == 404
    )

    assert client.post(f"/api/v1/notifications/{notif_id}/read", headers=s1_headers).status_code == 200
    after_read = client.get("/api/v1/notifications?unread_only=true", headers=s1_headers).json()
    assert after_read["unread_count"] == 0
    assert after_read["total"] == 0

    # Report second incident and test mark-all-read
    assert (
        client.post(
            "/api/v1/incidents",
            json={
                "title": "Minor Belt Alignment Warning",
                "description": "Conveyor tracking slightly off-center at idler #9.",
                "category": "equipment_failure",
                "severity": "medium",
                "priority": "medium",
                "mine_id": ids["m1"],
            },
            headers={"Authorization": f"Bearer {t['worker_m1']}"},
        ).status_code
        == 201
    )
    read_all = client.post("/api/v1/notifications/read-all", headers=s1_headers)
    assert read_all.status_code == 200
    assert read_all.json()["marked_read"] == 1
