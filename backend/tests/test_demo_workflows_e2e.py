"""End-to-end automated verification for all 7 demonstration roles, role dashboards, RBAC isolation, and Workflows A-D."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.api import deps as deps_mod
from app.api.deps import auth_rate_limiter
from app.api.routes import auth as auth_route
from app.core import seed as seed_mod
from app.core.database import Base, get_db
from app.core.seed import DEMO_EMAIL_DOMAIN, DEMO_ROLE_DIRECTORY, seed_demo_data
from app.core.security import hash_password
from app.main import app
from app.models import (
    AIDetectionEvent,
    Attachment,
    AuditLog,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    EnvironmentalSensor,
    Incident,
    IncidentHistory,
    Inspection,
    Mine,
    MineLocation,
    Notification,
    RefreshToken,
    Role,
    User,
    UserRole,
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


def test_demo_login_config_flag_and_six_role_demo_login_security(demo_e2e_env, monkeypatch):
    client = demo_e2e_env["client"]
    SessionLocal = demo_e2e_env["SessionLocal"]

    # 1. Disabled by default -> demo-config empty & demo-login strictly 403
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=False, ACCESS_TOKEN_EXPIRE_MINUTES=30),
    )
    res_off = client.get("/api/v1/auth/demo-config")
    assert res_off.status_code == 200
    assert res_off.json() == {"enabled": False, "label": None, "notice": None, "accounts": []}
    assert client.post("/api/v1/auth/demo-login", json={"role": "mine_manager"}).status_code == 403

    # 2. Enabled -> lists ONLY the 6 non-privileged demo roles (NEVER Super Admin, ZERO passwords/emails)
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=True, ACCESS_TOKEN_EXPIRE_MINUTES=30),
    )
    res_on = client.get("/api/v1/auth/demo-config")
    assert res_on.status_code == 200
    body = res_on.json()
    assert body["enabled"] is True
    assert body["label"] == "DEMO ENVIRONMENT"
    assert (
        body["notice"]
        == "Demo Environment — You are accessing simulated mining operations data. Changes may be visible to other demo users."
    )
    expected_public_roles = [
        "mine_manager",
        "safety_officer",
        "environmental_officer",
        "compliance_officer",
        "site_supervisor",
        "worker",
    ]
    assert [a["role"] for a in body["accounts"]] == expected_public_roles
    assert "super_admin" not in res_on.text.lower()
    assert "password" not in res_on.text.lower()
    for acc in body["accounts"]:
        assert set(acc.keys()) == {"role", "label", "description", "scope"}

    # 3. Super Admin and unknown roles are STRICTLY rejected (403) from /auth/demo-login
    assert client.post("/api/v1/auth/demo-login", json={"role": "super_admin"}).status_code == 403
    assert client.post("/api/v1/auth/demo-login", json={"role": "admin"}).status_code == 403
    assert client.post("/api/v1/auth/demo-login", json={"role": "nonexistent"}).status_code == 403

    # 4. All 6 designated demo roles authenticate cleanly via /auth/demo-login with real JWT + RBAC + AuditLog
    for role_code in expected_public_roles:
        dl = client.post("/api/v1/auth/demo-login", json={"role": role_code})
        assert dl.status_code == 200, f"demo-login failed for {role_code}: {dl.text}"
        tok = dl.json()["access_token"]
        assert dl.json()["user"]["roles"] == [role_code]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me.status_code == 200 and me.json()["roles"] == [role_code]
        dash = client.get("/api/v1/dashboard/overview", headers={"Authorization": f"Bearer {tok}"})
        assert dash.status_code == 200 and dash.json()["primary_role"] == role_code

    with SessionLocal() as db:
        demo_logins = db.scalars(select(AuditLog).where(AuditLog.action == "demo_user_login")).all()
        assert len(demo_logins) >= 6

    # 5. Strict demo-to-real isolation: create a real Super Admin, real Mine, and real Requirement
    with SessionLocal() as db:
        sa_role = db.scalar(select(Role).where(Role.code == "super_admin"))
        real_sa = User(
            email="private.real.admin@coalcorp.in",
            password_hash=hash_password("RealSecretPass!2026"),
            full_name="Private Real Super Admin",
            employee_code="REAL-SA-001",
            status="active",
            is_verified=True,
        )
        real_mine = Mine(
            code="REAL-OP-999",
            name="Real Production Colliery",
            mine_type="underground",
            state="Jharkhand",
            district="Dhanbad",
            status="active",
            is_demo=False,
        )
        real_req = ComplianceRequirement(
            code="REAL-STAT-999",
            title="Private Operational Statutory Filing",
            regulatory_category="Safety",
            authority_reference="CMR 2017",
            description="Must never be visible or writable by demo accounts.",
        )
        db.add_all([real_sa, real_mine, real_req])
        db.flush()
        db.add(UserRole(user_id=real_sa.id, role_id=sa_role.id))
        db.commit()
        real_sa_id = str(real_sa.id)
        real_mine_id = str(real_mine.id)
        real_req_id = str(real_req.id)

    try:
        # Real Super Admin still signs in via standard /auth/login
        real_login = client.post(
            "/api/v1/auth/login",
            json={"email": "private.real.admin@coalcorp.in", "password": "RealSecretPass!2026"},
        )
        assert real_login.status_code == 200

        h = demo_e2e_env["headers"]
        ids = demo_e2e_env["ids"]

        # Demo users NEVER see real Super Admin in /admin/assignable-users
        assignable = client.get("/api/v1/admin/assignable-users", headers=h["safety_officer"]).json()
        assert all(u["id"] != real_sa_id for u in assignable)
        assert all(u["email"].endswith(f"@{DEMO_EMAIL_DOMAIN}") for u in assignable)

        # Demo Safety Officer CANNOT assign a demo CA or inspection to real Super Admin (403)
        assert (
            client.post(
                "/api/v1/corrective-actions",
                json={
                    "title": "Attempt Assign Real Admin",
                    "description": "Must be blocked by demo isolation.",
                    "source_type": "incident",
                    "mine_id": ids["dhn"],
                    "assigned_to": real_sa_id,
                    "priority": "high",
                    "due_date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                },
                headers=h["safety_officer"],
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/inspections",
                json={
                    "title": "Attempt Inspect By Real Admin",
                    "category": "workplace_safety",
                    "mine_id": ids["dhn"],
                    "inspector_id": real_sa_id,
                    "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                },
                headers=h["compliance_officer"],
            ).status_code
            == 403
        )

        # Demo accounts CANNOT create incidents or compliance records on a real mine (403)
        assert (
            client.post(
                "/api/v1/incidents",
                json={
                    "title": "Demo Write On Real Mine",
                    "description": "Must be rejected with 403.",
                    "category": "worker_reported",
                    "severity": "medium",
                    "priority": "medium",
                    "mine_id": real_mine_id,
                },
                headers=h["worker"],
            ).status_code
            == 403
        )

        # Demo Compliance Officer NEVER sees real non-DEMO requirements and auto-prefixes created codes with DEMO-
        demo_reqs = client.get("/api/v1/compliance/requirements", headers=h["compliance_officer"]).json()
        assert all(r["id"] != real_req_id and r["code"].startswith("DEMO-") for r in demo_reqs)
        created_req = client.post(
            "/api/v1/compliance/requirements",
            json={
                "code": "CUSTOM-ISO-01",
                "title": "Demo Custom Filing Check",
                "regulatory_category": "Safety",
                "authority_reference": "Simulated Circular",
                "description": "Auto-prefixed with DEMO- for isolation.",
            },
            headers=h["compliance_officer"],
        )
        assert created_req.status_code == 201
        assert created_req.json()["code"] == "DEMO-CUSTOM-ISO-01"

        # Newly created demo incident is tagged is_demo=True and ingested reading is forced is_simulated=True
        new_inc = client.post(
            "/api/v1/incidents",
            json={
                "title": "Demo Worker Hazard Tag Verification",
                "description": "Verifying automatic is_demo=True tagging for demo users.",
                "category": "worker_reported",
                "severity": "low",
                "priority": "low",
                "mine_id": ids["dhn"],
            },
            headers=h["worker"],
        )
        assert new_inc.status_code == 201 and new_inc.json()["is_demo"] is True

        ing_forced = client.post(
            "/api/v1/environmental/readings/ingest",
            json={
                "sensor_id": ids["sensor_ch4"],
                "value": 0.42,
                "is_simulated": False,
                "source_protocol": "manual_field",
            },
            headers=h["environmental_officer"],
        )
        assert ing_forced.status_code == 201 and ing_forced.json()["is_simulated"] is True

        # 6. Hardened AI detection reference & attachment fail-closed isolation checks
        with SessionLocal() as db:
            real_ai_rel, _ = storage_service.save_bytes(b"\xff\xd8\xff\xe0real-ai-frame", "ai_annotated", "real_frame.jpg")
            real_ai = AIDetectionEvent(
                event_code="AI-REAL-999",
                source_type="image_upload",
                model_name="yolov8n.onnx",
                media_path=real_ai_rel,
                annotated_media_path=real_ai_rel,
                mine_id=real_mine.id,
                uploaded_by=real_sa.id,
                detections_json=[],
                detected_classes=["person"],
                violation_flag=True,
                max_confidence=0.9,
                review_status="pending_review",
                is_demo=False,
            )
            non_demo_ai_in_dhn = AIDetectionEvent(
                event_code="AI-NON-DEMO-DHN",
                source_type="image_upload",
                model_name="yolov8n.onnx",
                media_path="ai_uploads/non_demo_dhn.jpg",
                mine_id=uuid.UUID(ids["dhn"]),
                uploaded_by=real_sa.id,
                detections_json=[],
                detected_classes=["person"],
                violation_flag=True,
                max_confidence=0.85,
                review_status="pending_review",
                is_demo=False,
            )
            real_staged_rel, _ = storage_service.save_bytes(b"%PDF-1.4 real-private", "evidence_incident", "real_staged.pdf")
            real_staged_att = Attachment(
                uploaded_by=real_sa.id,
                entity_type="incident",
                entity_id=None,
                original_filename="real_staged.pdf",
                stored_path=real_staged_rel,
                content_type="application/pdf",
                file_size_bytes=21,
            )
            unlinked_ai_rel, _ = storage_service.save_bytes(b"\xff\xd8\xff\xe0unlinked-ai", "ai_annotated", "unlinked_demo_audit.jpg")
            db.add_all([real_ai, non_demo_ai_in_dhn, real_staged_att])
            db.commit()
            real_ai_id = str(real_ai.id)
            non_demo_ai_id = str(non_demo_ai_in_dhn.id)
            real_staged_att_id = str(real_staged_att.id)

        # (a) Nonexistent ai_detection_event_id -> 400
        assert (
            client.post(
                "/api/v1/incidents",
                json={
                    "title": "Bad AI Event Ref",
                    "description": "References non-existent AI detection UUID.",
                    "category": "equipment_hazard",
                    "severity": "medium",
                    "priority": "medium",
                    "mine_id": ids["dhn"],
                    "ai_detection_event_id": str(uuid.uuid4()),
                },
                headers=h["safety_officer"],
            ).status_code
            == 400
        )

        # (b) Cross-mine real ai_detection_event_id -> 403
        assert (
            client.post(
                "/api/v1/incidents",
                json={
                    "title": "Cross-Mine Real AI Link Attempt",
                    "description": "Must reject real mine AI event reference.",
                    "category": "equipment_hazard",
                    "severity": "medium",
                    "priority": "medium",
                    "mine_id": ids["dhn"],
                    "ai_detection_event_id": real_ai_id,
                },
                headers=h["safety_officer"],
            ).status_code
            == 403
        )

        # (c) Non-demo ai_detection_event_id even in same mine -> 403 for demo user
        assert (
            client.post(
                "/api/v1/incidents",
                json={
                    "title": "Non-Demo AI Event Link Attempt",
                    "description": "Demo account cannot link is_demo=False AI event.",
                    "category": "equipment_hazard",
                    "severity": "medium",
                    "priority": "medium",
                    "mine_id": ids["dhn"],
                    "ai_detection_event_id": non_demo_ai_id,
                },
                headers=h["safety_officer"],
            ).status_code
            == 403
        )

        # (d) Valid demo ai_detection_event_id in same demo mine -> 201
        valid_ai_inc = client.post(
            "/api/v1/incidents",
            json={
                "title": "Demo Valid AI Event Incident",
                "description": "Valid link to demo mine AI detection event.",
                "category": "ppe_violation",
                "severity": "high",
                "priority": "high",
                "mine_id": ids["dhn"],
                "ai_detection_event_id": ids["ai_pending_dhn"],
            },
            headers=h["safety_officer"],
        )
        assert valid_ai_inc.status_code == 201, valid_ai_inc.text
        assert valid_ai_inc.json()["ai_detection_event_id"] == ids["ai_pending_dhn"]

        # (e) Uploading attachment against real mine ai_detection entity_id -> 403
        assert (
            client.post(
                "/api/v1/files/upload",
                data={"entity_type": "ai_detection", "entity_id": real_ai_id},
                files={"file": ("spoof.jpg", b"\xff\xd8\xff\xe0fake-jpg", "image/jpeg")},
                headers=h["safety_officer"],
            ).status_code
            == 403
        )

        # (f) Downloading real user's staged/unlinked attachment fails closed -> 403
        assert client.get(f"/api/v1/files/{real_staged_att_id}/download", headers=h["safety_officer"]).status_code == 403

        # (g) Downloading real mine AI media -> 403; unreferenced AI media -> 404
        assert client.get(f"/api/v1/files/ai-media/{real_ai_rel}", headers=h["safety_officer"]).status_code == 403
        assert client.get(f"/api/v1/files/ai-media/{unlinked_ai_rel}", headers=h["safety_officer"]).status_code == 404
    finally:
        # Remove temporary entities so subsequent module tests see exact seeded 7-user / 3-mine / 16-worker-incident counts
        with SessionLocal() as db:
            for tmp_title in ("Demo Worker Hazard Tag Verification", "Demo Valid AI Event Incident"):
                tmp_inc = db.scalar(select(Incident).where(Incident.title == tmp_title))
                if tmp_inc is not None:
                    db.query(IncidentHistory).filter(IncidentHistory.incident_id == tmp_inc.id).delete()
                    db.delete(tmp_inc)
            db.query(Attachment).filter(Attachment.original_filename == "real_staged.pdf").delete()
            db.query(AIDetectionEvent).filter(
                AIDetectionEvent.event_code.in_(["AI-REAL-999", "AI-NON-DEMO-DHN"])
            ).delete(synchronize_session=False)
            db.query(RefreshToken).filter(RefreshToken.user_id == real_sa.id).delete()
            db.query(UserRole).filter(UserRole.user_id == real_sa.id).delete()
            db.query(AuditLog).filter(AuditLog.user_id == real_sa.id).delete()
            db.query(User).filter(User.email == "private.real.admin@coalcorp.in").delete()
            db.query(Mine).filter(Mine.code == "REAL-OP-999").delete()
            db.query(ComplianceRequirement).filter(
                ComplianceRequirement.code.in_(["REAL-STAT-999", "DEMO-CUSTOM-ISO-01"])
            ).delete(synchronize_session=False)
            db.commit()


def test_demo_login_rate_limiting_returns_429_and_resists_xff_spoofing(demo_e2e_env, monkeypatch):
    """Explicit HTTP 429 verification for POST /api/v1/auth/demo-login with verified proxy IP resolution."""
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=True, ACCESS_TOKEN_EXPIRE_MINUTES=30),
    )
    monkeypatch.setattr(
        deps_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AUTH_RATE_LIMIT_MAX_REQUESTS=3,
            AUTH_RATE_LIMIT_WINDOW_SECONDS=60,
            TRUSTED_PROXY_IPS="127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
            TRUSTED_CLIENT_IP_HEADER="",
        ),
    )
    auth_rate_limiter.max_requests = None
    auth_rate_limiter.window_seconds = None
    auth_rate_limiter.reset()

    try:
        # 1. Behind verified proxy: 3 demo logins allowed, 4th returns HTTP 429 + Retry-After
        with TestClient(app, client=("127.0.0.1", 50000)) as proxy_client:
            for _ in range(3):
                ok = proxy_client.post(
                    "/api/v1/auth/demo-login",
                    json={"role": "worker"},
                    headers={"X-Forwarded-For": "198.51.100.25"},
                )
                assert ok.status_code == 200, ok.text

            blocked = proxy_client.post(
                "/api/v1/auth/demo-login",
                json={"role": "worker"},
                headers={"X-Forwarded-For": "198.51.100.25"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers.get("retry-after", "0")) >= 1

            # Forging a fake leftmost X-Forwarded-For IP cannot bypass 429
            spoofed = proxy_client.post(
                "/api/v1/auth/demo-login",
                json={"role": "mine_manager"},
                headers={"X-Forwarded-For": "9.9.9.9, 198.51.100.25"},
            )
            assert spoofed.status_code == 429

            # Distinct client IP is unaffected
            other = proxy_client.post(
                "/api/v1/auth/demo-login",
                json={"role": "worker"},
                headers={"X-Forwarded-For": "198.51.100.26"},
            )
            assert other.status_code == 200

        # 2. Direct untrusted peer: rotating X-Forwarded-For headers cannot evade HTTP 429
        with TestClient(app, client=("198.51.100.88", 50000)) as direct_client:
            for i in range(3):
                ok = direct_client.post(
                    "/api/v1/auth/demo-login",
                    json={"role": "worker"},
                    headers={"X-Forwarded-For": f"203.0.113.{i + 50}"},
                )
                assert ok.status_code == 200
            blocked_direct = direct_client.post(
                "/api/v1/auth/demo-login",
                json={"role": "worker"},
                headers={"X-Forwarded-For": "203.0.113.200"},
            )
            assert blocked_direct.status_code == 429
    finally:
        auth_rate_limiter.max_requests = None
        auth_rate_limiter.window_seconds = None
        auth_rate_limiter.reset()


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


def test_demo_login_rejects_super_admin_non_demo_accounts_and_preserves_session_flow(demo_e2e_env, monkeypatch):
    """Regression coverage for the 6-role demo login cards, session lifecycle, and fail-closed isolation."""
    client = demo_e2e_env["client"]
    SessionLocal = demo_e2e_env["SessionLocal"]
    auth_rate_limiter.reset()

    expected_roles = [
        ("mine_manager", "Mine Manager"),
        ("safety_officer", "Safety Officer"),
        ("environmental_officer", "Environmental Officer"),
        ("compliance_officer", "Compliance Officer"),
        ("site_supervisor", "Site Supervisor"),
        ("worker", "Worker"),
    ]

    # 1. Server-side flag disabled -> cards hidden (demo-config disabled) and ALL 6 roles rejected (403)
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=False, ACCESS_TOKEN_EXPIRE_MINUTES=30),
    )
    off_cfg = client.get("/api/v1/auth/demo-config")
    assert off_cfg.status_code == 200
    assert off_cfg.json() == {"enabled": False, "label": None, "notice": None, "accounts": []}
    for role_code, _ in expected_roles:
        assert client.post("/api/v1/auth/demo-login", json={"role": role_code}).status_code == 403

    # 2. Server-side flag enabled -> exact 6 roles & labels exposed, zero emails/passwords/Super Admin
    auth_rate_limiter.reset()
    monkeypatch.setattr(
        auth_route,
        "get_settings",
        lambda: SimpleNamespace(ENABLE_DEMO_LOGIN_PANEL=True, ACCESS_TOKEN_EXPIRE_MINUTES=30),
    )
    on_cfg = client.get("/api/v1/auth/demo-config")
    assert on_cfg.status_code == 200
    cfg_body = on_cfg.json()
    assert cfg_body["enabled"] is True
    assert [(a["role"], a["label"]) for a in cfg_body["accounts"]] == expected_roles
    assert "@" not in on_cfg.text
    assert DEMO_EMAIL_DOMAIN not in on_cfg.text.lower()
    assert "super_admin" not in on_cfg.text.lower()
    assert "password" not in on_cfg.text.lower()

    # 3. Each of the 6 allowed roles signs in as its exact role and works with refresh + logout
    for role_code, _ in expected_roles:
        auth_rate_limiter.reset()
        login_res = client.post("/api/v1/auth/demo-login", json={"role": role_code})
        assert login_res.status_code == 200, f"demo-login failed for {role_code}: {login_res.text}"
        payload = login_res.json()
        assert payload["user"]["roles"] == [role_code]
        assert payload["user"]["email"].endswith(f"@{DEMO_EMAIL_DOMAIN}")
        assert (payload["user"]["employee_code"] or "").startswith("DEMO-EMP-")

        me_res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        assert me_res.status_code == 200
        assert me_res.json()["roles"] == [role_code]

        refresh_res = client.post("/api/v1/auth/refresh", json={"refresh_token": payload["refresh_token"]})
        assert refresh_res.status_code == 200
        rotated_access = refresh_res.json()["access_token"]
        rotated_refresh = refresh_res.json()["refresh_token"]

        logout_res = client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": rotated_refresh},
            headers={"Authorization": f"Bearer {rotated_access}"},
        )
        assert logout_res.status_code == 200
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": rotated_refresh}).status_code == 401

    # 4. Super Admin (any casing/whitespace) and non-demo account identifiers are strictly rejected (403)
    auth_rate_limiter.reset()
    for disallowed in (
        "super_admin",
        "SUPER_ADMIN",
        "  Super_Admin ",
        "admin",
        "real.worker@coalcorp.in",
        "private.real.admin@coalcorp.in",
    ):
        assert client.post("/api/v1/auth/demo-login", json={"role": disallowed}).status_code == 403

    # 5. Non-demo accounts & tampered demo-slot invariants are rejected by BOTH demo-config and demo-login
    demo_worker_email = auth_route.PUBLIC_DEMO_ROLE_EMAILS["worker"]
    with SessionLocal() as db:
        worker_role = db.scalar(select(Role).where(Role.code == "worker"))
        sa_role = db.scalar(select(Role).where(Role.code == "super_admin"))
        demo_worker = db.scalar(select(User).where(User.email == demo_worker_email))
        assert demo_worker is not None
        orig_emp_code = demo_worker.employee_code
        orig_mine_id = demo_worker.mine_id
        orig_status = demo_worker.status

        real_mine = Mine(
            code="REAL-NONDEMO-901",
            name="Real Non-Demo Colliery",
            mine_type="underground",
            state="Jharkhand",
            district="Dhanbad",
            status="active",
            is_demo=False,
        )
        real_worker = User(
            email="real.worker.nondemo@coalcorp.in",
            password_hash=hash_password("RealWorkerPass!2026"),
            full_name="Real Non-Demo Worker",
            employee_code="REAL-WRK-901",
            status="active",
            is_verified=True,
        )
        db.add_all([real_mine, real_worker])
        db.flush()
        real_worker.mine_id = real_mine.id
        db.add(UserRole(user_id=real_worker.id, role_id=worker_role.id))
        db.commit()
        real_mine_id = real_mine.id
        real_worker_id = real_worker.id
        demo_worker_id = demo_worker.id
        sa_role_id = sa_role.id

    try:
        # Presence of a real worker on a real mine NEVER leaks into demo-login
        auth_rate_limiter.reset()
        dl_wrk = client.post("/api/v1/auth/demo-login", json={"role": "worker"})
        assert dl_wrk.status_code == 200
        assert dl_wrk.json()["user"]["email"] == demo_worker_email

        # (a) Non-demo employee_code -> hidden from demo-config & 403 on demo-login
        with SessionLocal() as db:
            u = db.get(User, demo_worker_id)
            u.employee_code = "REAL-EMP-777"
            db.commit()
        cfg_a = client.get("/api/v1/auth/demo-config").json()
        assert "worker" not in [a["role"] for a in cfg_a["accounts"]]
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 403

        # (b) Bound to non-demo mine -> hidden from demo-config & 403 on demo-login
        with SessionLocal() as db:
            u = db.get(User, demo_worker_id)
            u.employee_code = orig_emp_code
            u.mine_id = real_mine_id
            db.commit()
        cfg_b = client.get("/api/v1/auth/demo-config").json()
        assert "worker" not in [a["role"] for a in cfg_b["accounts"]]
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 403

        # (c) Escalated with super_admin role -> hidden from demo-config & 403 on demo-login
        with SessionLocal() as db:
            u = db.get(User, demo_worker_id)
            u.mine_id = orig_mine_id
            db.add(UserRole(user_id=demo_worker_id, role_id=sa_role_id))
            db.commit()
        cfg_c = client.get("/api/v1/auth/demo-config").json()
        assert "worker" not in [a["role"] for a in cfg_c["accounts"]]
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 403

        # (d) Disabled demo account -> hidden from demo-config & 403 on demo-login
        with SessionLocal() as db:
            sa_link = db.scalar(
                select(UserRole).where(UserRole.user_id == demo_worker_id, UserRole.role_id == sa_role_id)
            )
            if sa_link is not None:
                db.delete(sa_link)
            u = db.get(User, demo_worker_id)
            u.status = "disabled"
            db.commit()
        cfg_d = client.get("/api/v1/auth/demo-config").json()
        assert "worker" not in [a["role"] for a in cfg_d["accounts"]]
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 403
    finally:
        with SessionLocal() as db:
            sa_link = db.scalar(
                select(UserRole).where(UserRole.user_id == demo_worker_id, UserRole.role_id == sa_role_id)
            )
            if sa_link is not None:
                db.delete(sa_link)
            u = db.get(User, demo_worker_id)
            if u is not None:
                u.employee_code = orig_emp_code
                u.mine_id = orig_mine_id
                u.status = orig_status
            rw = db.get(User, real_worker_id)
            if rw is not None:
                db.delete(rw)
            rm = db.get(Mine, real_mine_id)
            if rm is not None:
                db.delete(rm)
            db.commit()

    # 6. Rate limiting remains enforced on /auth/demo-login
    monkeypatch.setattr(
        deps_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AUTH_RATE_LIMIT_MAX_REQUESTS=2,
            AUTH_RATE_LIMIT_WINDOW_SECONDS=60,
            TRUSTED_PROXY_IPS="127.0.0.1,::1",
            TRUSTED_CLIENT_IP_HEADER="",
        ),
    )
    auth_rate_limiter.max_requests = None
    auth_rate_limiter.window_seconds = None
    auth_rate_limiter.reset()
    try:
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 200
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 200
        assert client.post("/api/v1/auth/demo-login", json={"role": "worker"}).status_code == 429
    finally:
        auth_rate_limiter.max_requests = None
        auth_rate_limiter.window_seconds = None
        auth_rate_limiter.reset()
