"""Automated tests for Phase 8 Notifications REST API, Mine-Scoped Delivery, and Real-Time WebSockets."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool
from starlette.websockets import WebSocketDisconnect

from app.core.database import Base, get_db
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.main import app
from app.models import Department, Mine, Permission, Role, RolePermission, User, UserRole
from app.websocket.manager import ws_manager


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


def test_websocket_releases_db_session_and_pool_connection_before_receive_loop(tmp_path):
    """Verify open WebSockets do not hold DB sessions/pool connections and disconnect cleanly."""
    db_file = tmp_path / "ws_pool_lifecycle.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        roles = _seed_rbac(db)
        mine = Mine(code="WS-M1", name="WS Pool Mine", mine_type="underground", state="JH", district="DHN")
        db.add(mine)
        db.flush()
        dept = Department(mine_id=mine.id, code="SAF", name="Safety")
        db.add(dept)
        db.flush()
        pw = hash_password("TestPass!2026")
        u1 = User(
            email="ws1@example.com",
            password_hash=pw,
            full_name="WS Officer One",
            employee_code="EMP-WS1",
            status="active",
            is_verified=True,
            mine_id=mine.id,
            department_id=dept.id,
        )
        u2 = User(
            email="ws2@example.com",
            password_hash=pw,
            full_name="WS Officer Two",
            employee_code="EMP-WS2",
            status="active",
            is_verified=True,
            mine_id=mine.id,
            department_id=dept.id,
        )
        u_sus = User(
            email="wssus@example.com",
            password_hash=pw,
            full_name="Suspended WS User",
            employee_code="EMP-WSSUS",
            status="suspended",
            is_verified=True,
            mine_id=mine.id,
            department_id=dept.id,
        )
        db.add_all([u1, u2, u_sus])
        db.flush()
        db.add_all([
            UserRole(user_id=u1.id, role_id=roles["safety_officer"].id),
            UserRole(user_id=u2.id, role_id=roles["worker"].id),
            UserRole(user_id=u_sus.id, role_id=roles["worker"].id),
        ])
        db.commit()
        u1_id, u2_id = str(u1.id), str(u2.id)
        t1 = create_access_token(u1_id, ["safety_officer"])
        t2 = create_access_token(u2_id, ["worker"])
        t_sus = create_access_token(str(u_sus.id), ["worker"])
        t_ref = create_refresh_token(u1_id)[0]

    assert engine.pool.checkedout() == 0

    session_stats = {"opened": 0, "closed": 0, "active": 0}

    def tracked_get_db():
        session_stats["opened"] += 1
        session_stats["active"] += 1
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
            session_stats["active"] -= 1
            session_stats["closed"] += 1

    app.dependency_overrides[get_db] = tracked_get_db
    try:
        with TestClient(app) as client:
            # 1. Invalid / refresh tokens fail before opening any DB session
            with pytest.raises(WebSocketDisconnect) as exc_bad:
                with client.websocket_connect("/api/v1/ws/notifications?token=invalid.jwt") as ws:
                    ws.receive_text()
            assert exc_bad.value.code == 4001

            with pytest.raises(WebSocketDisconnect) as exc_ref:
                with client.websocket_connect(f"/api/v1/ws/notifications?token={t_ref}") as ws:
                    ws.receive_text()
            assert exc_ref.value.code == 4001
            assert session_stats["opened"] == 0
            assert engine.pool.checkedout() == 0

            # 2. Suspended user opens one short-lived DB session, closes it immediately, and rejects with 4003
            with pytest.raises(WebSocketDisconnect) as exc_sus:
                with client.websocket_connect(f"/api/v1/ws/notifications?token={t_sus}") as ws:
                    ws.receive_text()
            assert exc_sus.value.code == 4003
            assert session_stats["opened"] == 1
            assert session_stats["closed"] == 1
            assert session_stats["active"] == 0
            assert engine.pool.checkedout() == 0

            # 3. Two simultaneous open WebSockets on a pool_size=1, max_overflow=0 pool do NOT exhaust or hold connections
            with client.websocket_connect(f"/api/v1/ws/notifications?token={t1}") as ws1:
                hello1 = json.loads(ws1.receive_text())
                assert hello1 == {"type": "connected", "user_id": u1_id}
                assert session_stats["active"] == 0
                assert engine.pool.checkedout() == 0

                with client.websocket_connect(f"/api/v1/ws/notifications?token={t2}") as ws2:
                    hello2 = json.loads(ws2.receive_text())
                    assert hello2 == {"type": "connected", "user_id": u2_id}
                    assert session_stats["active"] == 0
                    assert engine.pool.checkedout() == 0

                    # HTTP endpoint using the same 1-connection pool succeeds while both WebSockets are open
                    notif_res = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {t1}"})
                    assert notif_res.status_code == 200
                    assert session_stats["active"] == 0
                    assert engine.pool.checkedout() == 0

                    ws1.send_text("ping")
                    assert json.loads(ws1.receive_text()) == {"type": "pong"}
                    ws2.send_text("ping")
                    assert json.loads(ws2.receive_text()) == {"type": "pong"}

                    closed_before_disconnect = session_stats["closed"]

            # 4. Clean WebSocket disconnects trigger zero DB teardown/close activity and unregister connections
            assert session_stats["closed"] == closed_before_disconnect
            assert session_stats["active"] == 0
            assert engine.pool.checkedout() == 0
            assert u1_id not in ws_manager._connections
            assert u2_id not in ws_manager._connections
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
