"""Security hardening tests (Phase 12): headers, CORS, token reuse detection, rate limiting, upload magic bytes & path safety."""

from types import SimpleNamespace
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api import deps as deps_mod
from app.api.deps import auth_rate_limiter
from app.core.database import Base, get_db
from app.core.seed import seed_rbac
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import Attachment, AuditLog, Department, Mine, User, UserRole
from app.services.storage_service import storage_service


@pytest.fixture()
def sec_env(tmp_path):
    db_file = tmp_path / "phase12_security.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    orig_root = storage_service.root
    storage_service.root = storage_root

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    with SessionLocal() as db:
        roles = seed_rbac(db)
        user = User(
            email="sec.admin@example.com",
            password_hash=hash_password("SecHard!2026"),
            full_name="Security Auditor",
            employee_code="SEC-001",
            status="active",
            is_verified=True,
        )
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_id=roles["super_admin"].id))
        db.commit()
        user_id = str(user.id)

    app.dependency_overrides[get_db] = _override_get_db
    auth_rate_limiter.reset()

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": SessionLocal,
            "user_id": user_id,
            "headers": {"Authorization": f"Bearer {create_access_token(user_id, ['super_admin'])}"},
            "tmp_path": tmp_path,
            "storage_root": storage_root,
        }

    auth_rate_limiter.reset()
    app.dependency_overrides.clear()
    storage_service.root = orig_root
    engine.dispose()


def test_security_headers_and_cors_configuration(sec_env):
    client = sec_env["client"]

    # Security headers present on health check
    health = client.get("/health")
    assert health.status_code == 200
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert health.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in (health.headers.get("permissions-policy") or "")

    # Auth endpoints enforce no-store cache headers
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "sec.admin@example.com", "password": "SecHard!2026"},
    )
    assert login_res.status_code == 200
    assert login_res.headers.get("cache-control") == "no-store"

    # CORS allows configured local frontend origin & exposes Content-Disposition
    preflight_ok = client.options(
        "/api/v1/reports/export/csv",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
        },
    )
    assert preflight_ok.status_code == 200
    assert preflight_ok.headers.get("access-control-allow-origin") == "http://localhost:5173"

    # Actual CORS response exposes Content-Disposition for cross-origin file downloads
    cors_get = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert "Content-Disposition" in (cors_get.headers.get("access-control-expose-headers") or "")

    # Untrusted origin is not echoed in Access-Control-Allow-Origin
    cors_bad = client.get("/health", headers={"Origin": "https://evil.example.net"})
    assert cors_bad.headers.get("access-control-allow-origin") is None


def test_refresh_token_rotation_reuse_detection_and_logout(sec_env):
    client = sec_env["client"]
    SessionLocal = sec_env["SessionLocal"]

    # 1. Login -> token pair 1
    r1 = client.post(
        "/api/v1/auth/login",
        json={"email": "sec.admin@example.com", "password": "SecHard!2026"},
    )
    assert r1.status_code == 200
    rt1 = r1.json()["refresh_token"]

    # 2. Rotate -> token pair 2 (rt1 is now revoked)
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert r2.status_code == 200
    rt2 = r2.json()["refresh_token"]
    assert rt2 != rt1

    # 3. Replaying revoked rt1 triggers reuse detection and invalidates rt2 as well!
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert replay.status_code == 401
    assert "invalidated" in replay.json()["detail"].lower()

    # Confirm rt2 is now revoked too
    after_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
    assert after_replay.status_code == 401

    # Verify security audit event recorded
    with SessionLocal() as db:
        reuse_log = db.scalar(select(AuditLog).where(AuditLog.action == "refresh_token_reuse_detected"))
        assert reuse_log is not None

    # 4. Fresh login + explicit logout revokes refresh token
    r3 = client.post(
        "/api/v1/auth/login",
        json={"email": "sec.admin@example.com", "password": "SecHard!2026"},
    )
    assert r3.status_code == 200
    at3 = r3.json()["access_token"]
    rt3 = r3.json()["refresh_token"]

    out = client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": rt3},
        headers={"Authorization": f"Bearer {at3}"},
    )
    assert out.status_code == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": rt3}).status_code == 401


def test_auth_rate_limiting_per_forwarded_client_ip(sec_env, monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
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
        # Verify rate limiter reads limits dynamically from Settings
        assert auth_rate_limiter.max_requests == 3
        assert auth_rate_limiter.window_seconds == 60

        # 1. Verified trusted proxy (127.0.0.1): X-Forwarded-For parsed right-to-left
        with TestClient(app, client=("127.0.0.1", 50000)) as proxy_client:
            for _ in range(3):
                res = proxy_client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                    headers={"X-Forwarded-For": "203.0.113.10"},
                )
                assert res.status_code == 401

            # 4th attempt from same IP blocked with 429 + Retry-After
            blocked = proxy_client.post(
                "/api/v1/auth/login",
                json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers.get("retry-after", "0")) >= 1

            # Spoofing a fake leftmost IP or trailing private proxy hop CANNOT bypass rate limit on 203.0.113.10
            spoofed_left = proxy_client.post(
                "/api/v1/auth/login",
                json={"email": "sec.admin@example.com", "password": "SecHard!2026"},
                headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.10, 10.0.0.5"},
            )
            assert spoofed_left.status_code == 429

            # Distinct real IP behind trusted proxy is unaffected
            other_ip = proxy_client.post(
                "/api/v1/auth/login",
                json={"email": "sec.admin@example.com", "password": "SecHard!2026"},
                headers={"X-Forwarded-For": "203.0.113.11"},
            )
            assert other_ip.status_code == 200

        # 2. Untrusted direct peer (198.51.100.77): forged X-Forwarded-For & CF headers are IGNORED
        with TestClient(app, client=("198.51.100.77", 50000)) as direct_client:
            for i in range(3):
                res = direct_client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                    headers={
                        "X-Forwarded-For": f"192.0.2.{i + 1}",
                        "CF-Connecting-IP": f"192.0.2.{i + 10}",
                        "True-Client-IP": f"192.0.2.{i + 20}",
                    },
                )
                assert res.status_code == 401

            # Rotating spoofed headers on the 4th attempt still hits 429 against 198.51.100.77
            blocked_direct = direct_client.post(
                "/api/v1/auth/login",
                json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                headers={
                    "X-Forwarded-For": "192.0.2.99",
                    "CF-Connecting-IP": "192.0.2.100",
                },
            )
            assert blocked_direct.status_code == 429

        # 3. Render managed ingress (RENDER=true): True-Client-IP overrides spoofed X-Forwarded-For
        auth_rate_limiter.reset()
        monkeypatch.setenv("RENDER", "true")
        with TestClient(app, client=("172.71.195.123", 50000)) as render_client:
            for i in range(3):
                r = render_client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                    headers={
                        "True-Client-IP": "198.51.100.42",
                        "X-Forwarded-For": f"1.1.1.{i}, 198.51.100.42, 172.71.195.123, 10.226.90.65",
                    },
                )
                assert r.status_code == 401
            assert (
                render_client.post(
                    "/api/v1/auth/login",
                    json={"email": "sec.admin@example.com", "password": "WrongPassword!1"},
                    headers={
                        "True-Client-IP": "198.51.100.42",
                        "X-Forwarded-For": "9.9.9.9, 198.51.100.42, 172.71.195.123, 10.226.90.65",
                    },
                ).status_code
                == 429
            )
    finally:
        auth_rate_limiter.max_requests = None
        auth_rate_limiter.window_seconds = None
        auth_rate_limiter.reset()


def test_file_upload_magic_bytes_entity_allowlist_and_path_traversal_defense(sec_env):
    client = sec_env["client"]
    h = sec_env["headers"]
    tmp_path = sec_env["tmp_path"]

    # 1. HTML script disguised as JPEG rejected
    bad_jpg = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "incident"},
        files={"file": ("exploit.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg")},
        headers=h,
    )
    assert bad_jpg.status_code == 400
    assert "JPEG" in bad_jpg.json()["detail"]

    # 2. Arbitrary bytes disguised as PDF rejected
    bad_pdf = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "compliance"},
        files={"file": ("fake.pdf", b"MZ\x90\x00not-a-pdf", "application/pdf")},
        headers=h,
    )
    assert bad_pdf.status_code == 400
    assert "PDF" in bad_pdf.json()["detail"]

    # 3. Binary NUL bytes disguised as plain text rejected
    bad_txt = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "general"},
        files={"file": ("bin.txt", b"hello\x00world", "text/plain")},
        headers=h,
    )
    assert bad_txt.status_code == 400

    # 4. Disallowed entity_type rejected
    bad_entity = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "../../etc"},
        files={"file": ("ok.pdf", b"%PDF-1.4 valid-doc", "application/pdf")},
        headers=h,
    )
    assert bad_entity.status_code == 400

    # 5. Legitimate PDF upload succeeds
    good_pdf = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "compliance"},
        files={"file": ("valid_report.pdf", b"%PDF-1.4 valid-governance-report", "application/pdf")},
        headers=h,
    )
    assert good_pdf.status_code == 201

    # 6. Sibling-directory prefix traversal defense (is_relative_to check)
    sibling_dir = tmp_path / "storage_evil"
    sibling_dir.mkdir(exist_ok=True)
    secret_file = sibling_dir / "secret.txt"
    secret_file.write_text("top-secret", encoding="utf-8")

    with pytest.raises(HTTPException) as exc1:
        storage_service.resolve_path("../storage_evil/secret.txt")
    assert exc1.value.status_code == 400

    with pytest.raises(HTTPException) as exc2:
        storage_service.resolve_path("/etc/passwd")
    assert exc2.value.status_code == 400

    # 7. General upload rejects entity_id
    bad_gen = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "general", "entity_id": str(uuid.uuid4())},
        files={"file": ("note.txt", b"hello", "text/plain")},
        headers=h,
    )
    assert bad_gen.status_code == 400


def test_fail_closed_staged_dangling_attachments_and_unreferenced_ai_media(sec_env):
    client = sec_env["client"]
    h_sa = sec_env["headers"]
    SessionLocal = sec_env["SessionLocal"]

    with SessionLocal() as db:
        roles = seed_rbac(db)
        m1 = Mine(code="SEC-M1", name="Sec Mine 1", mine_type="underground", state="JH", district="DHN", is_demo=False)
        db.add(m1)
        db.flush()
        d1 = Department(mine_id=m1.id, code="SAF", name="Safety")
        db.add(d1)
        db.flush()
        u_worker = User(
            email="sec.worker@example.com",
            password_hash=hash_password("SecHard!2026"),
            full_name="Sec Worker",
            employee_code="SEC-WRK-1",
            status="active",
            is_verified=True,
            mine_id=m1.id,
            department_id=d1.id,
        )
        u_safety = User(
            email="sec.safety@example.com",
            password_hash=hash_password("SecHard!2026"),
            full_name="Sec Safety",
            employee_code="SEC-SAF-1",
            status="active",
            is_verified=True,
            mine_id=m1.id,
            department_id=d1.id,
        )
        db.add_all([u_worker, u_safety])
        db.flush()
        db.add_all([
            UserRole(user_id=u_worker.id, role_id=roles["worker"].id),
            UserRole(user_id=u_safety.id, role_id=roles["safety_officer"].id),
        ])
        db.commit()
        h_worker = {"Authorization": f"Bearer {create_access_token(str(u_worker.id), ['worker'])}"}
        h_safety = {"Authorization": f"Bearer {create_access_token(str(u_safety.id), ['safety_officer'])}"}

    # 1. Staged incident upload (entity_id=None): uploader can download (200), other user with incidents:view is DENIED (403)
    staged = client.post(
        "/api/v1/files/upload",
        data={"entity_type": "incident"},
        files={"file": ("staged_evidence.pdf", b"%PDF-1.4 staged-secret", "application/pdf")},
        headers=h_worker,
    )
    assert staged.status_code == 201
    staged_id = staged.json()["id"]
    assert client.get(f"/api/v1/files/{staged_id}/download", headers=h_worker).status_code == 200
    assert client.get(f"/api/v1/files/{staged_id}/download", headers=h_safety).status_code == 403

    # 2. Dangling attachment pointing to a non-existent incident UUID fails closed (403) for non-uploaders
    with SessionLocal() as db:
        att = db.get(Attachment, uuid.UUID(staged_id))
        att.entity_id = str(uuid.uuid4())
        db.commit()
    assert client.get(f"/api/v1/files/{staged_id}/download", headers=h_safety).status_code == 403

    # 3. Unreferenced file on disk in ai_annotated/ is rejected (404) even for super_admin
    rel_unlinked, _ = storage_service.save_bytes(b"\xff\xd8\xff\xe0orphan-ai-frame", "ai_annotated", "orphan_frame.jpg")
    assert client.get(f"/api/v1/files/ai-media/{rel_unlinked}", headers=h_safety).status_code == 404
    assert client.get(f"/api/v1/files/ai-media/{rel_unlinked}", headers=h_sa).status_code == 404
