"""Unit tests for hardened Super Admin CLI initialization in app.cli."""

from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app import cli
from app.core.database import Base
from app.core.security import verify_password
from app.models import AuditLog, Role, User, UserRole


@pytest.fixture()
def isolated_cli_db(tmp_path, monkeypatch):
    """Provide an isolated temporary database for CLI tests without touching Neon or mineguard_dev.db."""
    db_file = tmp_path / "cli_test.db"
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

    monkeypatch.setattr(cli, "session_scope", _test_session_scope)
    try:
        yield SessionLocal
    finally:
        engine.dispose()


def test_plaintext_password_cli_flag_is_rejected():
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(
            [
                "init-superadmin",
                "--email",
                "admin@example.com",
                "--name",
                "Admin User",
                "--password",
                "Plaintext!123",
            ]
        )
    assert exc.value.code == 2


def test_invalid_email_rejected_before_db_access(monkeypatch, capsys):
    db_called = False

    @contextmanager
    def _fail_if_called():
        nonlocal db_called
        db_called = True
        raise AssertionError("Database session should not be opened for invalid email")
        yield  # pragma: no cover

    monkeypatch.setattr(cli, "session_scope", _fail_if_called)

    for bad_email in ("not-an-email", "admin@", "admin@invalid", "spaces in@example.com"):
        rc = cli.main(["init-superadmin", "--email", bad_email, "--name", "Admin User"])
        assert rc == 1
        assert "Invalid email address" in capsys.readouterr().err
        assert db_called is False


def test_interactive_getpass_mismatch_and_weak_password(isolated_cli_db, monkeypatch, capsys):
    # Mismatched password confirmation
    prompts = iter(["StrongPass!123", "DifferentPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(["init-superadmin", "--email", "admin@example.com", "--name", "Admin User"])
    assert rc == 1
    assert "Passwords do not match" in capsys.readouterr().err

    # Weak password
    prompts = iter(["weakpass", "weakpass"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(["init-superadmin", "--email", "admin@example.com", "--name", "Admin User"])
    assert rc == 1
    assert "Error:" in capsys.readouterr().err

    with isolated_cli_db() as db:
        assert db.scalars(select(User)).all() == []


def test_init_superadmin_normalizes_email_hashes_argon2_and_prevents_duplicates(
    isolated_cli_db, monkeypatch, capsys
):
    prompts = iter(["StrongPass!123", "StrongPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))

    rc = cli.main(
        [
            "init-superadmin",
            "--email",
            "  Super.Admin@Example.COM  ",
            "--name",
            "Primary Super Admin",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "super.admin@example.com" in out
    assert "StrongPass!123" not in out

    with isolated_cli_db() as db:
        user = db.scalar(select(User).where(User.email == "super.admin@example.com"))
        assert user is not None
        assert user.employee_code == "EMP-ADMIN-001"
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password("StrongPass!123", user.password_hash) is True

        roles = db.scalars(
            select(Role.code).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
        ).all()
        assert roles == ["super_admin"]

        audit = db.scalar(select(AuditLog).where(AuditLog.action == "init_superadmin"))
        assert audit is not None
        assert audit.new_state == {"email": "super.admin@example.com", "role": "super_admin"}

    # Duplicate Super Admin blocked without --force
    prompts = iter(["AnotherPass!123", "AnotherPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(["init-superadmin", "--email", "second@example.com", "--name", "Second Admin"])
    assert rc == 1
    assert "Super Admin already exists" in capsys.readouterr().err

    # Duplicate email blocked even with --force
    prompts = iter(["AnotherPass!123", "AnotherPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(
        [
            "init-superadmin",
            "--email",
            "SUPER.ADMIN@example.com",
            "--name",
            "Duplicate Email Admin",
            "--employee-code",
            "EMP-ADMIN-002",
            "--force",
        ]
    )
    assert rc == 1
    assert "already exists" in capsys.readouterr().err

    # Duplicate employee_code blocked cleanly with --force
    prompts = iter(["AnotherPass!123", "AnotherPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(
        [
            "init-superadmin",
            "--email",
            "second@example.com",
            "--name",
            "Second Admin",
            "--employee-code",
            "EMP-ADMIN-001",
            "--force",
        ]
    )
    assert rc == 1
    assert "employee code 'EMP-ADMIN-001' already exists" in capsys.readouterr().err

    # Distinct email + distinct employee_code + --force succeeds
    prompts = iter(["AnotherPass!123", "AnotherPass!123"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(prompts))
    rc = cli.main(
        [
            "init-superadmin",
            "--email",
            "second@example.com",
            "--name",
            "Second Admin",
            "--employee-code",
            "EMP-ADMIN-002",
            "--force",
        ]
    )
    assert rc == 0
    with isolated_cli_db() as db:
        users = db.scalars(select(User).order_by(User.employee_code)).all()
        assert [u.employee_code for u in users] == ["EMP-ADMIN-001", "EMP-ADMIN-002"]
