"""Management CLI for MineGuard Nexus (Super Admin initialization, RBAC sync, and guarded demo seeding/cleanup)."""

import argparse
import getpass
import json
import os
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from app.core.database import session_scope
from app.core.seed import cleanup_demo_data, seed_demo_data, seed_rbac
from app.core.security import hash_password, validate_password_strength
from app.models import Role, User, UserRole
from app.services.audit_service import record_audit_log

_EMAIL_ADAPTER = TypeAdapter(EmailStr)


def validate_and_normalize_email(raw_email: str) -> str:
    """Validate email syntax via Pydantic EmailStr and return normalized lowercase address."""
    validated = _EMAIL_ADAPTER.validate_python(raw_email.strip())
    return str(validated).lower()


def cmd_init_superadmin(args: argparse.Namespace) -> int:
    try:
        email = validate_and_normalize_email(args.email)
    except ValidationError:
        print(f"Error: Invalid email address '{args.email}'.", file=sys.stderr)
        return 1

    full_name = args.name.strip()
    if len(full_name) < 2:
        print("Error: Full name must be at least 2 characters long.", file=sys.stderr)
        return 1

    employee_code = args.employee_code.strip() if args.employee_code else None

    password = None
    if args.password_env:
        password = os.environ.get(args.password_env)
        if not password:
            print(
                f"Error: Environment variable '{args.password_env}' is not set or empty.",
                file=sys.stderr,
            )
            return 1
    if not password:
        password = getpass.getpass("Enter Super Admin password: ")
        confirm = getpass.getpass("Confirm Super Admin password: ")
        if password != confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1

    err = validate_password_strength(password)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    with session_scope() as db:
        role_map = seed_rbac(db)
        super_role: Role = role_map["super_admin"]

        existing_super = db.scalar(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .where(UserRole.role_id == super_role.id)
        )
        if existing_super is not None and not args.force:
            print(
                f"Super Admin already exists ({existing_super.email}). Use --force to create an additional Super Admin.",
                file=sys.stderr,
            )
            return 1

        existing_email = db.scalar(select(User).where(User.email == email))
        if existing_email is not None:
            print(f"Error: A user with email '{email}' already exists.", file=sys.stderr)
            return 1

        if employee_code:
            existing_emp = db.scalar(select(User).where(User.employee_code == employee_code))
            if existing_emp is not None:
                print(
                    f"Error: A user with employee code '{employee_code}' already exists.",
                    file=sys.stderr,
                )
                return 1

        user = User(
            email=email,
            password_hash=hash_password(password),
            full_name=full_name,
            employee_code=employee_code,
            status="active",
            is_verified=True,
        )
        db.add(user)
        db.flush()

        db.add(UserRole(user_id=user.id, role_id=super_role.id, assigned_by=user.id))
        record_audit_log(
            db,
            user_id=user.id,
            action="init_superadmin",
            entity_type="user",
            entity_id=str(user.id),
            new_state={"email": email, "role": "super_admin"},
            metadata={"via": "cli"},
        )
        print(f"Super Admin initialized successfully for {email} (id={user.id}).")
    return 0


def cmd_seed_rbac(_args: argparse.Namespace) -> int:
    with session_scope() as db:
        role_map = seed_rbac(db)
        print(f"RBAC synchronized: {len(role_map)} system roles active.")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    demo_pw = None
    if args.demo_users:
        env_var = args.password_env or "MINEGUARD_DEMO_PASSWORD"
        demo_pw = os.environ.get(env_var)
        if not demo_pw:
            if args.password_env:
                print(
                    f"Error: Environment variable '{args.password_env}' is not set or empty.",
                    file=sys.stderr,
                )
                return 1
            demo_pw = getpass.getpass("Enter password to assign to demo role accounts: ")
            confirm = getpass.getpass("Confirm demo role accounts password: ")
            if demo_pw != confirm:
                print("Error: Passwords do not match.", file=sys.stderr)
                return 1
        err = validate_password_strength(demo_pw)
        if err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    try:
        with session_scope() as db:
            result = seed_demo_data(
                db,
                include_demo_users=args.demo_users,
                demo_password=demo_pw,
                include_demo_superadmin=args.include_demo_superadmin,
                allow_demo=args.confirm_demo_mode,
            )
            print(json.dumps(result, indent=2))
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_cleanup_demo(args: argparse.Namespace) -> int:
    if not args.dry_run and not args.yes:
        print(
            "Error: Refusing to delete demo records without --yes. Run with --dry-run first to inspect what will be removed.",
            file=sys.stderr,
        )
        return 1

    with session_scope() as db:
        result = cleanup_demo_data(db, dry_run=args.dry_run)
        print(json.dumps(result, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MineGuard Nexus Administrative CLI",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init-superadmin",
        help="Create the initial Super Administrator account",
        allow_abbrev=False,
    )
    p_init.add_argument("--email", required=True, help="Super Admin email address")
    p_init.add_argument("--name", required=True, help="Super Admin full name")
    p_init.add_argument("--employee-code", default="EMP-ADMIN-001", help="Employee code")
    p_init.add_argument(
        "--password-env",
        help="Optional environment variable name holding the password (otherwise prompted interactively)",
    )
    p_init.add_argument("--force", action="store_true", help="Allow creating another Super Admin")

    sub.add_parser(
        "seed-rbac",
        help="Synchronize the 7 system roles and 35 permissions (safe in production)",
        allow_abbrev=False,
    )

    p_seed = sub.add_parser(
        "seed",
        help="Seed clearly flagged demonstration data (requires DEMO_MODE=true or --confirm-demo-mode)",
        allow_abbrev=False,
    )
    p_seed.add_argument("--demo-users", action="store_true", help="Also create demo role accounts & full demo workflows")
    p_seed.add_argument(
        "--include-demo-superadmin",
        action="store_true",
        help="Also create a separate demo Super Admin account (@demo.mineguard.example.com)",
    )
    p_seed.add_argument(
        "--password-env",
        help="Environment variable holding the password for demo accounts (defaults to MINEGUARD_DEMO_PASSWORD or interactive prompt)",
    )
    p_seed.add_argument(
        "--confirm-demo-mode",
        action="store_true",
        help="Explicitly confirm demo seeding in non-production environments when DEMO_MODE=false",
    )

    p_cleanup = sub.add_parser(
        "cleanup-demo",
        help="Safely remove ONLY demo-flagged records and demo users while preserving real operational data",
        allow_abbrev=False,
    )
    p_cleanup.add_argument(
        "--dry-run",
        action="store_true",
        help="Report demo records that would be removed without modifying the database",
    )
    p_cleanup.add_argument(
        "--yes",
        action="store_true",
        help="Confirm deletion of demo-flagged records",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "init-superadmin":
        return cmd_init_superadmin(args)
    if args.command == "seed-rbac":
        return cmd_seed_rbac(args)
    if args.command == "seed":
        return cmd_seed(args)
    if args.command == "cleanup-demo":
        return cmd_cleanup_demo(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
