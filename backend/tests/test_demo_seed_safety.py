"""Automated tests for 3-mine, 7-role demo seeding, verification, password rotation, enable/disable & safe cleanup."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

from app import cli
from app.core import seed as seed_mod
from app.core.database import Base, get_db
from app.core.seed import (
    DEMO_EMAIL_DOMAIN,
    DEMO_MINE_CODE,
    DEMO_MINE_CODES,
    DEMO_ROLE_DIRECTORY,
    seed_demo_data,
    seed_rbac,
)
from app.core.security import hash_password, verify_password
from app.main import app
from app.models import (
    AIDetectionEvent,
    AlertThreshold,
    AuditLog,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    Department,
    EnvironmentalReading,
    EnvironmentalSensor,
    Incident,
    Inspection,
    InspectionFinding,
    Mine,
    MineLocation,
    Notification,
    Permission,
    RefreshToken,
    Role,
    User,
    UserRole,
    Worker,
)


@pytest.fixture()
def isolated_seed_env(tmp_path, monkeypatch):
    db_file = tmp_path / "demo_platform_safety.db"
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

    @contextmanager
    def _test_session_scope():
        db = SessionLocal()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(cli, "session_scope", _test_session_scope)
    app.dependency_overrides[get_db] = _override_get_db

    try:
        yield {"SessionLocal": SessionLocal, "monkeypatch": monkeypatch, "tmp_path": tmp_path}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _mock_settings(
    monkeypatch,
    environment: str = "development",
    demo_mode: bool = False,
    enable_demo_seed: bool = False,
):
    monkeypatch.setattr(
        seed_mod,
        "get_settings",
        lambda: SimpleNamespace(
            ENVIRONMENT=environment,
            DEMO_MODE=demo_mode,
            ENABLE_DEMO_SEED=enable_demo_seed,
        ),
    )


def test_demo_seed_guards_and_production_block(isolated_seed_env, capsys):
    SessionLocal = isolated_seed_env["SessionLocal"]
    mp = isolated_seed_env["monkeypatch"]

    # 1. Default ENABLE_DEMO_SEED=false & DEMO_MODE=false blocks seeding without explicit opt-in
    _mock_settings(mp, environment="development", demo_mode=False, enable_demo_seed=False)
    rc = cli.main(["seed-demo"])
    assert rc == 1
    assert "ENABLE_DEMO_SEED=false" in capsys.readouterr().err

    # 2. Production blocks demo seeding even with --confirm-demo-seed when ENABLE_DEMO_SEED=false
    _mock_settings(mp, environment="production", demo_mode=False, enable_demo_seed=False)
    rc_prod = cli.main(["seed-demo", "--confirm-demo-seed"])
    assert rc_prod == 1
    assert "ENVIRONMENT=production" in capsys.readouterr().err

    # 3. seed-rbac is ALWAYS safe in production and creates 7 roles & 35 permissions, 0 mines/users
    rc_rbac = cli.main(["seed-rbac"])
    assert rc_rbac == 0
    assert "7 system roles" in capsys.readouterr().out

    with SessionLocal() as db:
        assert db.scalar(select(func.count(Role.id))) == 7
        assert db.scalar(select(func.count(Permission.id))) == 35
        assert db.scalar(select(func.count(Mine.id))) == 0
        assert db.scalar(select(func.count(User.id))) == 0


def test_demo_seed_completeness_idempotency_verify_and_all_seven_logins(isolated_seed_env, capsys):
    SessionLocal = isolated_seed_env["SessionLocal"]
    mp = isolated_seed_env["monkeypatch"]
    _mock_settings(mp, environment="development", enable_demo_seed=True)

    # Step 1: Seed 3 mines, 21 depts, 18 locations, thresholds, sensors, readings, requirements WITHOUT demo users
    with SessionLocal() as db:
        res1 = seed_demo_data(db, include_demo_users=False)
    assert res1["status"] == "seeded"
    assert res1["mine_code"] == DEMO_MINE_CODE
    assert tuple(res1["mine_codes"]) == DEMO_MINE_CODES
    assert res1["created"]["mines"] == 3
    assert res1["created"]["departments"] == 21
    assert res1["created"]["locations"] == 18
    assert res1["created"]["thresholds"] == 33
    assert res1["created"]["sensors"] == 15
    assert res1["created"]["readings"] == 180
    assert res1["created"]["compliance_requirements"] == 21
    assert res1["created"]["demo_users"] == 0

    # Step 2: Re-run WITH --demo-users & unique generated Argon2id passwords
    with SessionLocal() as db:
        res2 = seed_demo_data(
            db,
            include_demo_users=True,
            generate_passwords=True,
            include_demo_superadmin=True,
        )
    assert res2["status"] == "seeded"
    assert res2["created"]["mines"] == 0
    assert res2["created"]["sensors"] == 0
    assert res2["created"]["readings"] == 0
    assert res2["created"]["demo_users"] == 7
    assert res2["created"]["workers"] == 18
    assert res2["created"]["incidents"] == 32
    assert res2["created"]["worker_hazard_reports"] == 16
    assert res2["created"]["ai_events"] == 26
    assert res2["created"]["corrective_actions"] == 24
    assert res2["created"]["compliance_records"] == 25
    assert res2["created"]["inspections"] == 16
    assert res2["created"]["inspection_findings"] == 22
    assert res2["created"]["notifications"] == 42
    assert res2["created"]["audit_logs"] == 56

    creds = res2["provisioned_credentials"]
    assert len(creds) == 7
    passwords = [info["password"] for info in creds.values()]
    assert len(set(passwords)) == 7  # Every single role received a distinct strong random password

    # Step 3: Third run is 100% idempotent (zero new rows, zero duplicate records)
    with SessionLocal() as db:
        res3 = seed_demo_data(db, include_demo_users=True, generate_passwords=True)
    assert res3["status"] == "already_seeded"
    assert all(v == 0 for v in res3["created"].values())

    # Step 4: CLI verify-demo succeeds with zero deficits and all 7 accounts verified
    assert cli.main(["verify-demo"]) == 0
    verify_out = json.loads(capsys.readouterr().out)
    assert verify_out["verified"] is True
    assert verify_out["deficits"] == {}
    assert len(verify_out["accounts"]) == 7
    assert all(a["present"] for a in verify_out["accounts"])

    # Step 5: Verify data integrity, is_demo flags, separation of duties, and zero global thresholds created
    with SessionLocal() as db:
        assert db.scalar(select(func.count(AlertThreshold.id)).where(AlertThreshold.mine_id.is_(None))) == 0
        assert all(m.is_demo for m in db.scalars(select(Mine)).all())
        assert all(w.is_demo for w in db.scalars(select(Worker)).all())
        assert all(i.is_demo for i in db.scalars(select(Incident)).all())
        assert all(e.is_demo for e in db.scalars(select(AIDetectionEvent)).all())
        assert all(e.source_type == "demo_simulation" for e in db.scalars(select(AIDetectionEvent)).all())
        assert all(r.is_simulated for r in db.scalars(select(EnvironmentalReading)).all())

        # Offline sensors present for realistic telemetry status demonstration
        offline_sensors = db.scalar(
            select(func.count(EnvironmentalSensor.id)).where(EnvironmentalSensor.status == "offline")
        )
        assert offline_sensors == 2

        # Separation of duties preserved in verified demo CAs
        verified_cas = db.scalars(select(CorrectiveAction).where(CorrectiveAction.verified_by.is_not(None))).all()
        assert len(verified_cas) >= 3
        assert all(ca.verified_by != ca.assigned_to for ca in verified_cas)

        # Operational demo users belong to DEMO-DHN-001 with matching department; super_admin is platform-wide
        demo_mine = db.scalar(select(Mine).where(Mine.code == DEMO_MINE_CODE))
        for u in db.scalars(select(User)).all():
            assert u.email.endswith(f"@{DEMO_EMAIL_DOMAIN}")
            if u.email == f"admin@{DEMO_EMAIL_DOMAIN}":
                assert u.mine_id is None
            else:
                assert u.mine_id == demo_mine.id
                assert u.department_id is not None

    # Step 6: Verify ALL 7 @mineguard.demo accounts pass Pydantic EmailStr login endpoint
    with TestClient(app) as client:
        for entry in DEMO_ROLE_DIRECTORY:
            role_code = entry["role"]
            login = client.post(
                "/api/v1/auth/login",
                json={"email": entry["email"], "password": creds[role_code]["password"]},
            )
            assert login.status_code == 200, f"Login failed for {entry['email']}: {login.text}"
            assert login.json()["user"]["roles"] == [role_code]


def test_rotate_passwords_and_disable_enable_demo_users(isolated_seed_env, capsys):
    SessionLocal = isolated_seed_env["SessionLocal"]
    mp = isolated_seed_env["monkeypatch"]
    tmp_path = isolated_seed_env["tmp_path"]
    _mock_settings(mp, environment="development", enable_demo_seed=True)

    # Create a real non-demo user to confirm demo rotation/disable never touches real accounts
    with SessionLocal() as db:
        roles = seed_rbac(db)
        real_admin = User(
            email="real.admin@coalcorp.in",
            password_hash=hash_password("RealAdminPass!2026"),
            full_name="Real Platform Admin",
            employee_code="REAL-ADM-001",
            status="active",
            is_verified=True,
        )
        db.add(real_admin)
        db.flush()
        db.add(UserRole(user_id=real_admin.id, role_id=roles["super_admin"].id))
        db.commit()

    # Seed demo users with generated passwords
    with SessionLocal() as db:
        seed_res = seed_demo_data(db, include_demo_users=True, generate_passwords=True)
    old_creds = seed_res["provisioned_credentials"]

    # Log in as demo safety officer to create an active refresh token
    with TestClient(app) as client:
        r_login = client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": old_creds["safety_officer"]["password"]},
        )
        assert r_login.status_code == 200

    # Rotate all demo passwords via CLI and write credentials file
    creds_file = tmp_path / "rotated_demo_creds.txt"
    assert cli.main(["rotate-demo-passwords", "--credentials-out", str(creds_file)]) == 0
    assert creds_file.exists()
    out_text = capsys.readouterr().out
    assert "Rotated 7 demo passwords" in out_text

    # Parse rotated credentials file
    new_creds = {}
    for line in creds_file.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            role_code, email, pwd = [p.strip() for p in line.split("|")]
            new_creds[role_code] = {"email": email, "password": pwd}
    assert len(new_creds) == 7
    assert new_creds["safety_officer"]["password"] != old_creds["safety_officer"]["password"]

    # Active refresh tokens for demo users must be revoked
    with SessionLocal() as db:
        safety_user = db.scalar(select(User).where(User.email == f"safety@{DEMO_EMAIL_DOMAIN}"))
        unrevoked = db.scalar(
            select(func.count(RefreshToken.id)).where(
                RefreshToken.user_id == safety_user.id,
                RefreshToken.is_revoked.is_(False),
            )
        )
        assert unrevoked == 0

    with TestClient(app) as client:
        # Old password rejected, new password works
        assert client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": old_creds["safety_officer"]["password"]},
        ).status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": new_creds["safety_officer"]["password"]},
        ).status_code == 200

        # Disable demo users via CLI -> demo login blocked (403), real admin unaffected (200)
        assert cli.main(["disable-demo-users"]) == 0
        disable_out = json.loads(capsys.readouterr().out)
        assert disable_out["status"] == "inactive"
        assert disable_out["count"] == 7

        assert client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": new_creds["safety_officer"]["password"]},
        ).status_code == 403
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "real.admin@coalcorp.in", "password": "RealAdminPass!2026"},
        ).status_code == 200

        # Re-enable demo users via CLI -> demo login succeeds again
        assert cli.main(["enable-demo-users"]) == 0
        enable_out = json.loads(capsys.readouterr().out)
        assert enable_out["status"] == "active"
        assert enable_out["count"] == 7

        assert client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": new_creds["safety_officer"]["password"]},
        ).status_code == 200

    with SessionLocal() as db:
        audit_actions = set(db.scalars(select(AuditLog.action)).all())
        assert {"demo_passwords_rotated", "demo_users_disabled", "demo_users_enabled"}.issubset(audit_actions)


def test_cleanup_demo_removes_only_demo_and_preserves_real_operational_data(
    isolated_seed_env, monkeypatch, capsys
):
    SessionLocal = isolated_seed_env["SessionLocal"]
    _mock_settings(monkeypatch, environment="development", enable_demo_seed=True)

    # 1. Seed real Super Admin + real operational mine and full operational records
    with SessionLocal() as db:
        roles = seed_rbac(db)
        real_pw = hash_password("RealSuperAdmin!2026")
        real_sa = User(
            email="real.superadmin@example.com",
            password_hash=real_pw,
            full_name="Primary Super Admin",
            employee_code="EMP-ADMIN-001",
            status="active",
            is_verified=True,
        )
        real_mine = Mine(
            code="REAL-JH-01",
            name="Jharia Operational Colliery",
            mine_type="underground",
            state="Jharkhand",
            district="Dhanbad",
            status="active",
            is_demo=False,
        )
        db.add_all([real_sa, real_mine])
        db.flush()
        db.add(UserRole(user_id=real_sa.id, role_id=roles["super_admin"].id))

        real_dept = Department(mine_id=real_mine.id, code="REAL-SAF", name="Real Safety Dept")
        db.add(real_dept)
        db.flush()
        real_loc = MineLocation(mine_id=real_mine.id, department_id=real_dept.id, code="REAL-L1", name="Real Seam 1")
        db.add(real_loc)
        db.flush()

        real_mgr = User(
            email="real.manager@example.com",
            password_hash=real_pw,
            full_name="Real Mine Manager",
            employee_code="EMP-REAL-002",
            mine_id=real_mine.id,
            department_id=real_dept.id,
            status="active",
        )
        db.add(real_mgr)
        db.flush()
        db.add(UserRole(user_id=real_mgr.id, role_id=roles["mine_manager"].id))

        real_worker = Worker(
            employee_id="REAL-WRK-001",
            full_name="Real Underground Worker",
            designation="Operator",
            mine_id=real_mine.id,
            department_id=real_dept.id,
            location_id=real_loc.id,
            is_demo=False,
        )
        now = datetime.now(timezone.utc)
        real_inc = Incident(
            incident_number="INC-REAL-001",
            title="Real Operational Hazard",
            description="Must survive cleanup-demo intact.",
            category="unsafe_working_conditions",
            severity="high",
            priority="high",
            status="reported",
            mine_id=real_mine.id,
            department_id=real_dept.id,
            location_id=real_loc.id,
            reported_by=real_mgr.id,
            is_demo=False,
        )
        real_req = ComplianceRequirement(
            code="CMR-REAL-01",
            title="Real Statutory Filing",
            regulatory_category="Safety",
            authority_reference="CMR 2017",
            description="Real requirement",
        )
        global_th = AlertThreshold(
            parameter_type="methane",
            mine_id=None,
            unit="% v/v",
            warning_max=0.75,
            critical_max=1.25,
        )
        real_sensor = EnvironmentalSensor(
            sensor_code="REAL-CH4-01",
            name="Real Field Methane Sensor",
            parameter_type="methane",
            unit="% v/v",
            mine_id=real_mine.id,
            location_id=real_loc.id,
            data_source="iot_mqtt",
            is_demo=False,
        )
        db.add_all([real_worker, real_inc, real_req, global_th, real_sensor])
        db.flush()

        db.add_all([
            CorrectiveAction(
                action_code="CA-REAL-001",
                title="Real Action",
                description="Must survive cleanup",
                source_type="incident",
                incident_id=real_inc.id,
                mine_id=real_mine.id,
                department_id=real_dept.id,
                assigned_to=real_mgr.id,
                created_by=real_sa.id,
                due_date=now + timedelta(days=5),
                is_demo=False,
            ),
            ComplianceRecord(
                requirement_id=real_req.id,
                mine_id=real_mine.id,
                department_id=real_dept.id,
                status="compliant",
                is_demo=False,
            ),
            Inspection(
                inspection_code="INSP-REAL-001",
                title="Real Safety Audit",
                category="workplace_safety",
                mine_id=real_mine.id,
                department_id=real_dept.id,
                inspector_id=real_mgr.id,
                scheduled_at=now,
                status="scheduled",
                is_demo=False,
            ),
            EnvironmentalReading(
                sensor_id=real_sensor.id,
                mine_id=real_mine.id,
                parameter_type="methane",
                value=0.31,
                unit="% v/v",
                alert_level="normal",
                is_simulated=False,
                source_protocol="mqtt",
            ),
        ])
        db.commit()

    # 2. Seed full 3-mine, 7-role demo dataset
    with SessionLocal() as db:
        seed_res = seed_demo_data(
            db,
            include_demo_users=True,
            generate_passwords=True,
            include_demo_superadmin=True,
        )
    assert seed_res["created"]["demo_users"] == 7
    assert seed_res["created"]["mines"] == 3

    # 3. CLI cleanup-demo refuses without --yes or --dry-run
    assert cli.main(["cleanup-demo"]) == 1
    assert "--yes" in capsys.readouterr().err

    # 4. CLI cleanup-demo --dry-run reports exact demo counts and deletes NOTHING
    assert cli.main(["cleanup-demo", "--dry-run"]) == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["dry_run"] is True
    assert dry_out["counts"]["mines"] == 3
    assert dry_out["counts"]["demo_users"] == 7
    assert dry_out["counts"]["incidents"] == 32
    assert dry_out["counts"]["ai_events"] == 26
    assert dry_out["counts"]["corrective_actions"] == 24
    assert dry_out["counts"]["environmental_readings"] == 180
    assert dry_out["counts"]["notifications"] == 42

    with SessionLocal() as db:
        assert db.scalar(select(func.count(Mine.id))) == 4  # 1 real + 3 demo still untouched

    # 5. Execute actual cleanup-demo --yes
    assert cli.main(["cleanup-demo", "--yes"]) == 0
    clean_out = json.loads(capsys.readouterr().out)
    assert clean_out["dry_run"] is False
    assert clean_out["counts"]["mines"] == 3
    assert clean_out["counts"]["demo_users"] == 7

    # 6. Verify ZERO demo data remains AND 100% of real data + real Super Admin survived untouched!
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Mine.id))) == 1
        assert db.scalar(select(Mine.code)) == "REAL-JH-01"
        assert db.scalar(select(func.count(Department.id))) == 1
        assert db.scalar(select(func.count(MineLocation.id))) == 1

        remaining_users = {u.email: u for u in db.scalars(select(User)).all()}
        assert set(remaining_users.keys()) == {"real.superadmin@example.com", "real.manager@example.com"}
        assert verify_password("RealSuperAdmin!2026", remaining_users["real.superadmin@example.com"].password_hash)

        assert db.scalar(select(func.count(Worker.id))) == 1
        assert db.scalar(select(func.count(Incident.id))) == 1
        assert db.scalar(select(func.count(AIDetectionEvent.id))) == 0
        assert db.scalar(select(func.count(CorrectiveAction.id))) == 1
        assert db.scalar(select(func.count(ComplianceRequirement.id))) == 1
        assert db.scalar(select(func.count(ComplianceRecord.id))) == 1
        assert db.scalar(select(func.count(Inspection.id))) == 1
        assert db.scalar(select(func.count(InspectionFinding.id))) == 0
        assert db.scalar(select(func.count(EnvironmentalSensor.id))) == 1
        assert db.scalar(select(func.count(EnvironmentalReading.id))) == 1
        assert db.scalar(select(func.count(AlertThreshold.id))) == 1  # global threshold preserved!
        assert db.scalar(select(func.count(Notification.id))) == 0

        # Immutable audit trail preserved and recorded cleanup
        audit_actions = set(db.scalars(select(AuditLog.action)).all())
        assert {"demo_data_seeded", "demo_data_cleaned"}.issubset(audit_actions)
