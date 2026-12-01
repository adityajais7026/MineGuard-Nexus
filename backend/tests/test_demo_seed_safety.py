"""Automated tests for Phase 10 (DEMO-DHN-001 dataset) & Phase 11 (DEMO_MODE guards & safe cleanup)."""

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
    cleanup_demo_data,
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
    Mine,
    MineLocation,
    Permission,
    Role,
    User,
    UserRole,
    Worker,
)


@pytest.fixture()
def isolated_seed_env(tmp_path, monkeypatch):
    db_file = tmp_path / "phase10_11_demo_safety.db"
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
        yield {"SessionLocal": SessionLocal, "monkeypatch": monkeypatch}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _mock_settings(monkeypatch, environment: str = "development", demo_mode: bool = False):
    monkeypatch.setattr(
        seed_mod,
        "get_settings",
        lambda: SimpleNamespace(ENVIRONMENT=environment, DEMO_MODE=demo_mode),
    )


def test_demo_mode_guards_and_production_block(isolated_seed_env, capsys):
    SessionLocal = isolated_seed_env["SessionLocal"]
    mp = isolated_seed_env["monkeypatch"]

    # 1. Default DEMO_MODE=false blocks seeding without explicit opt-in
    _mock_settings(mp, environment="development", demo_mode=False)
    rc = cli.main(["seed"])
    assert rc == 1
    assert "DEMO_MODE=false" in capsys.readouterr().err

    # 2. Production blocks demo seeding even with --confirm-demo-mode when DEMO_MODE=false
    _mock_settings(mp, environment="production", demo_mode=False)
    rc_prod = cli.main(["seed", "--confirm-demo-mode"])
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


def test_demo_seed_completeness_idempotency_and_login(isolated_seed_env):
    SessionLocal = isolated_seed_env["SessionLocal"]
    mp = isolated_seed_env["monkeypatch"]
    _mock_settings(mp, environment="development", demo_mode=True)

    # Step 1: Seed base mine & telemetry WITHOUT demo users first
    with SessionLocal() as db:
        res1 = seed_demo_data(db, include_demo_users=False)
    assert res1["status"] == "seeded"
    assert res1["mine_code"] == DEMO_MINE_CODE
    assert res1["created"]["mines"] == 1
    assert res1["created"]["departments"] == 5
    assert res1["created"]["locations"] == 6
    assert res1["created"]["thresholds"] == 10
    assert res1["created"]["sensors"] == 10
    assert res1["created"]["readings"] == 120
    assert res1["created"]["compliance_requirements"] == 6
    assert res1["created"]["demo_users"] == 0

    # Step 2: Re-run WITH --demo-users (verifies old already_seeded bug is fixed!)
    with SessionLocal() as db:
        res2 = seed_demo_data(db, include_demo_users=True, demo_password="DemoStrong!2026")
    assert res2["status"] == "seeded"
    assert res2["created"]["mines"] == 0
    assert res2["created"]["sensors"] == 0
    assert res2["created"]["readings"] == 0
    assert res2["created"]["demo_users"] == 6
    assert res2["created"]["workers"] == 10
    assert res2["created"]["incidents"] == 24
    assert res2["created"]["ai_events"] == 16
    assert res2["created"]["corrective_actions"] == 15
    assert res2["created"]["compliance_records"] == 6
    assert res2["created"]["inspections"] == 6
    assert res2["created"]["notifications"] == 6

    # Step 3: Third run is 100% idempotent (zero new rows)
    with SessionLocal() as db:
        res3 = seed_demo_data(db, include_demo_users=True, demo_password="DemoStrong!2026")
    assert res3["status"] == "already_seeded"
    assert all(v == 0 for v in res3["created"].values())

    # Verify data quality, is_demo flags, separation of duties, and zero global thresholds created
    with SessionLocal() as db:
        assert db.scalar(select(func.count(AlertThreshold.id)).where(AlertThreshold.mine_id.is_(None))) == 0
        assert all(m.is_demo for m in db.scalars(select(Mine)).all())
        assert all(w.is_demo for w in db.scalars(select(Worker)).all())
        assert all(i.is_demo for i in db.scalars(select(Incident)).all())
        assert all(e.is_demo for e in db.scalars(select(AIDetectionEvent)).all())
        assert all(r.is_simulated for r in db.scalars(select(EnvironmentalReading)).all())

        # Separation of duties preserved in verified demo CAs
        verified_cas = db.scalars(select(CorrectiveAction).where(CorrectiveAction.verified_by.is_not(None))).all()
        assert len(verified_cas) >= 4
        assert all(ca.verified_by != ca.assigned_to for ca in verified_cas)

        # Every operational demo user belongs to DEMO-DHN-001 with a matching department
        demo_mine = db.scalar(select(Mine).where(Mine.code == DEMO_MINE_CODE))
        for u in db.scalars(select(User)).all():
            assert u.email.endswith(f"@{DEMO_EMAIL_DOMAIN}")
            assert u.mine_id == demo_mine.id
            assert u.department_id is not None

    # Verify demo user passes Pydantic EmailStr login endpoint
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": f"safety@{DEMO_EMAIL_DOMAIN}", "password": "DemoStrong!2026"},
        )
        assert login.status_code == 200
        assert login.json()["user"]["roles"] == ["safety_officer"]


def test_cleanup_demo_removes_only_demo_and_preserves_real_operational_data(
    isolated_seed_env, monkeypatch, capsys
):
    SessionLocal = isolated_seed_env["SessionLocal"]
    _mock_settings(monkeypatch, environment="development", demo_mode=True)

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

    # 2. Seed full demo dataset INCLUDING separate demo superadmin
    with SessionLocal() as db:
        seed_res = seed_demo_data(
            db,
            include_demo_users=True,
            demo_password="DemoStrong!2026",
            include_demo_superadmin=True,
        )
    assert seed_res["created"]["demo_users"] == 7

    # 3. CLI cleanup-demo refuses without --yes or --dry-run
    assert cli.main(["cleanup-demo"]) == 1
    assert "--yes" in capsys.readouterr().err

    # 4. CLI cleanup-demo --dry-run reports exact demo counts and deletes NOTHING
    assert cli.main(["cleanup-demo", "--dry-run"]) == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["dry_run"] is True
    assert dry_out["counts"]["mines"] == 1
    assert dry_out["counts"]["demo_users"] == 7
    assert dry_out["counts"]["incidents"] == 24
    assert dry_out["counts"]["ai_events"] == 16
    assert dry_out["counts"]["corrective_actions"] == 15
    assert dry_out["counts"]["environmental_readings"] == 120

    with SessionLocal() as db:
        assert db.scalar(select(func.count(Mine.id))) == 2  # still untouched after dry-run

    # 5. Execute actual cleanup-demo --yes
    assert cli.main(["cleanup-demo", "--yes"]) == 0
    clean_out = json.loads(capsys.readouterr().out)
    assert clean_out["dry_run"] is False
    assert clean_out["counts"]["mines"] == 1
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
        assert db.scalar(select(func.count(EnvironmentalSensor.id))) == 1
        assert db.scalar(select(func.count(EnvironmentalReading.id))) == 1
        assert db.scalar(select(func.count(AlertThreshold.id))) == 1  # global threshold preserved!

        # Immutable audit trail preserved and recorded cleanup
        audit_actions = set(db.scalars(select(AuditLog.action)).all())
        assert {"demo_data_seeded", "demo_data_cleaned"}.issubset(audit_actions)
