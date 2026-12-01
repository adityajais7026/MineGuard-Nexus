"""Automated tests for Phase 5 Environmental Monitoring sensors, thresholds, evaluation, and alerts."""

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
def env_ctx(tmp_path):
    db_file = tmp_path / "env_monitoring.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="ENV-M1", name="Env Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="ENV-M2", name="Env Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="ENV", name="Environmental Cell")
        d2 = Department(mine_id=m2.id, code="ENV2", name="Mine Two Env")
        db.add_all([d1, d2])
        db.flush()

        l1 = MineLocation(mine_id=m1.id, department_id=d1.id, code="VENT-R1", name="Return Airway 1", zone_type="ventilation", risk_classification="high")
        l2 = MineLocation(mine_id=m2.id, department_id=d2.id, code="ETP-2", name="Mine Two ETP", zone_type="surface", risk_classification="medium")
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
            "environmental_officer": make_user("env@example.com", "Env Officer", "EMP-ENV", "environmental_officer", m1.id, d1.id),
            "site_supervisor": make_user("sup@example.com", "Site Supervisor", "EMP-SUP", "site_supervisor", m1.id, d1.id),
            "worker": make_user("wrk@example.com", "Miner One", "EMP-WRK", "worker", m1.id, d1.id),
        }
        db.commit()

        headers = {
            key: {"Authorization": f"Bearer {create_access_token(str(u.id), [key])}"}
            for key, u in users.items()
        }
        ids = {
            "m1": str(m1.id),
            "m2": str(m2.id),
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


def test_environmental_sensors_thresholds_priority_simulation_and_ca(env_ctx):
    client = env_ctx["client"]
    h = env_ctx["headers"]
    ids = env_ctx["ids"]

    # 1. Sensor registration across expanded parameters (methane, pm2_5, water_quality, noise)
    # Cross-mine sensor registration -> 403; cross-mine location -> 400
    assert (
        client.post(
            "/api/v1/environmental/sensors",
            json={
                "sensor_code": "S-BAD-M2",
                "name": "Cross Mine Sensor",
                "parameter_type": "methane",
                "unit": "% v/v",
                "mine_id": ids["m2"],
            },
            headers=h["environmental_officer"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/environmental/sensors",
            json={
                "sensor_code": "S-BAD-LOC",
                "name": "Cross Mine Loc",
                "parameter_type": "methane",
                "unit": "% v/v",
                "mine_id": ids["m1"],
                "location_id": ids["l2"],
            },
            headers=h["environmental_officer"],
        ).status_code
        == 400
    )

    s_ch4 = client.post(
        "/api/v1/environmental/sensors",
        json={
            "sensor_code": "sens-ch4-01",
            "name": "Return Airway CH4 Analyzer",
            "parameter_type": "methane",
            "unit": "% v/v",
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "data_source": "simulated",
        },
        headers=h["environmental_officer"],
    )
    assert s_ch4.status_code == 201, s_ch4.text
    assert s_ch4.json()["sensor_code"] == "SENS-CH4-01"
    s_ch4_id = s_ch4.json()["id"]

    # Duplicate sensor code -> 409
    assert (
        client.post(
            "/api/v1/environmental/sensors",
            json={
                "sensor_code": "SENS-CH4-01",
                "name": "Dup",
                "parameter_type": "methane",
                "unit": "% v/v",
                "mine_id": ids["m1"],
            },
            headers=h["environmental_officer"],
        ).status_code
        == 409
    )

    s_water = client.post(
        "/api/v1/environmental/sensors",
        json={
            "sensor_code": "SENS-PH-01",
            "name": "ETP Discharge pH Probe",
            "parameter_type": "water_quality",
            "unit": "pH",
            "mine_id": ids["m1"],
            "data_source": "manual_field",
        },
        headers=h["environmental_officer"],
    )
    assert s_water.status_code == 201
    s_water_id = s_water.json()["id"]

    s_pm25 = client.post(
        "/api/v1/environmental/sensors",
        json={
            "sensor_code": "SENS-PM25-01",
            "name": "Coal Handling Plant PM2.5",
            "parameter_type": "pm2_5",
            "unit": "µg/m3",
            "mine_id": ids["m1"],
            "data_source": "simulated",
        },
        headers=h["environmental_officer"],
    )
    assert s_pm25.status_code == 201

    # Sensor PATCH update
    upd_s = client.patch(
        f"/api/v1/environmental/sensors/{s_pm25.json()['id']}",
        json={"name": "CHP Main PM2.5 Monitor", "status": "online"},
        headers=h["environmental_officer"],
    )
    assert upd_s.status_code == 200
    assert upd_s.json()["name"] == "CHP Main PM2.5 Monitor"

    # 2. Threshold creation, validation, global vs mine-specific override priority
    # Invalid bounds rejected
    assert (
        client.post(
            "/api/v1/environmental/thresholds",
            json={"parameter_type": "pm2_5", "unit": "µg/m3", "warning_max": 100, "critical_max": 50},
            headers=h["super_admin"],
        ).status_code
        == 400
    )

    # Global methane threshold: warn 0.75, crit 1.25
    th_global = client.post(
        "/api/v1/environmental/thresholds",
        json={
            "parameter_type": "methane",
            "unit": "% v/v",
            "warning_max": 0.75,
            "critical_max": 1.25,
            "regulatory_reference": "CMR 2017 Reg. 153",
        },
        headers=h["super_admin"],
    )
    assert th_global.status_code == 201, th_global.text
    th_global_id = th_global.json()["id"]

    # Environmental officer cannot edit global threshold -> 403
    assert (
        client.put(
            f"/api/v1/environmental/thresholds/{th_global_id}",
            json={"warning_max": 0.5, "critical_max": 1.0, "is_active": True},
            headers=h["environmental_officer"],
        ).status_code
        == 403
    )

    # Environmental officer creates stricter mine-specific methane override: warn 0.60, crit 1.00
    th_m1 = client.post(
        "/api/v1/environmental/thresholds",
        json={
            "parameter_type": "methane",
            "mine_id": ids["m1"],
            "unit": "% v/v",
            "warning_max": 0.60,
            "critical_max": 1.00,
            "regulatory_reference": "Mine 1 Stricter Seam Standard",
        },
        headers=h["environmental_officer"],
    )
    assert th_m1.status_code == 201, th_m1.text
    th_m1_id = th_m1.json()["id"]

    # Duplicate mine-specific threshold -> 409
    assert (
        client.post(
            "/api/v1/environmental/thresholds",
            json={"parameter_type": "methane", "mine_id": ids["m1"], "unit": "% v/v", "warning_max": 0.5},
            headers=h["environmental_officer"],
        ).status_code
        == 409
    )

    # Dual-bound water quality pH threshold (min + max)
    th_ph = client.post(
        "/api/v1/environmental/thresholds",
        json={
            "parameter_type": "water_quality",
            "mine_id": ids["m1"],
            "unit": "pH",
            "warning_min": 6.5,
            "warning_max": 8.5,
            "critical_min": 5.5,
            "critical_max": 9.0,
            "regulatory_reference": "CPCB Effluent Norms",
        },
        headers=h["environmental_officer"],
    )
    assert th_ph.status_code == 201

    # 3. Verify mine-specific override takes precedence over global threshold!
    # Value 1.10 is below global crit (1.25) but above Mine 1 crit (1.00) -> MUST evaluate critical
    ing_ch4 = client.post(
        "/api/v1/environmental/readings/ingest",
        json={"sensor_id": s_ch4_id, "value": 1.10, "is_simulated": False, "source_protocol": "manual_field"},
        headers=h["environmental_officer"],
    )
    assert ing_ch4.status_code == 201
    assert ing_ch4.json()["alert_level"] == "critical"

    # Update mine-specific methane threshold to crit 1.30 -> 1.10 becomes warning
    upd_th = client.put(
        f"/api/v1/environmental/thresholds/{th_m1_id}",
        json={"warning_max": 0.80, "critical_max": 1.30, "is_active": True},
        headers=h["environmental_officer"],
    )
    assert upd_th.status_code == 200
    ing_ch4_2 = client.post(
        "/api/v1/environmental/readings/ingest",
        json={"sensor_id": s_ch4_id, "value": 1.10, "is_simulated": False},
        headers=h["environmental_officer"],
    )
    assert ing_ch4_2.json()["alert_level"] == "warning"

    # Water quality dual-bound check: pH 7.2 -> normal, pH 4.9 -> critical + notifies officers
    assert (
        client.post(
            "/api/v1/environmental/readings/ingest",
            json={"sensor_id": s_water_id, "value": 7.2, "is_simulated": False},
            headers=h["environmental_officer"],
        ).json()["alert_level"]
        == "normal"
    )
    bad_ph = client.post(
        "/api/v1/environmental/readings/ingest",
        json={"sensor_id": s_water_id, "value": 4.9, "is_simulated": False},
        headers=h["environmental_officer"],
    )
    assert bad_ph.status_code == 201
    assert bad_ph.json()["alert_level"] == "critical"

    with env_ctx["SessionLocal"]() as db:
        notified = {
            str(n.user_id)
            for n in db.scalars(select(Notification).where(Notification.entity_id == s_water_id)).all()
        }
        assert ids["users"]["environmental_officer"] in notified
        assert ids["users"]["safety_officer"] in notified
        assert ids["users"]["mine_manager"] in notified

    # 4. Simulated cycle generates explicitly marked simulated readings for all 3 online sensors
    sim = client.post("/api/v1/environmental/simulate-cycle?inject_breach=true", headers=h["environmental_officer"])
    assert sim.status_code == 200
    assert sim.json()["simulated"] is True
    assert sim.json()["count"] == 3
    assert all(r["is_simulated"] is True for r in sim.json()["readings"])

    # Cross-mine query guard on sensors/readings/thresholds
    assert client.get(f"/api/v1/environmental/sensors?mine_id={ids['m2']}", headers=h["environmental_officer"]).status_code == 403
    assert client.get(f"/api/v1/environmental/readings?mine_id={ids['m2']}", headers=h["environmental_officer"]).status_code == 403

    # 5. Environmental Officer assigns environmental corrective action on breach
    ca = client.post(
        "/api/v1/corrective-actions",
        json={
            "title": "Acid Mine Drainage pH Neutralization Check",
            "description": "Lime dosing pump calibration required at ETP discharge.",
            "source_type": "environmental",
            "mine_id": ids["m1"],
            "assigned_to": ids["users"]["site_supervisor"],
            "priority": "urgent",
            "due_date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        },
        headers=h["environmental_officer"],
    )
    assert ca.status_code == 201, ca.text
