"""Management CLI for MineGuard Nexus (Super Admin init, RBAC sync, guarded demo seeding, verification & rotation)."""

import argparse
import getpass
import json
import os
from pathlib import Path
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from app.core.database import session_scope
from app.core.seed import (
    DEMO_ROLE_DIRECTORY,
    cleanup_demo_data,
    rotate_demo_passwords,
    seed_demo_data,
    seed_rbac,
    set_demo_users_status,
    verify_demo_data,
)
from app.core.security import hash_password, validate_password_strength
from app.models import Role, User, UserRole
from app.services.audit_service import record_audit_log

_EMAIL_ADAPTER = TypeAdapter(EmailStr)


def validate_and_normalize_email(raw_email: str) -> str:
    """Validate email syntax via Pydantic EmailStr and return normalized lowercase address."""
    validated = _EMAIL_ADAPTER.validate_python(raw_email.strip())
    return str(validated).lower()


def _write_credentials_file(path_str: str, creds: dict[str, dict[str, str]]) -> None:
    target = Path(path_str)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# MineGuard Nexus — Generated Demonstration Credentials (DO NOT COMMIT TO GIT)",
        "# Rotate anytime via: python -m app.cli rotate-demo-passwords",
        "",
    ]
    for role_code, info in creds.items():
        lines.append(f"{role_code:22s} | {info['email']:28s} | {info['password']}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass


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


def _collect_per_role_env_passwords(include_superadmin: bool) -> dict[str, str] | None:
    found: dict[str, str] = {}
    for entry in DEMO_ROLE_DIRECTORY:
        if entry["role"] == "super_admin" and not include_superadmin:
            continue
        val = os.environ.get(entry["env_var"])
        if val:
            found[entry["role"]] = val
    expected_count = len(DEMO_ROLE_DIRECTORY) if include_superadmin else len(DEMO_ROLE_DIRECTORY) - 1
    return found if len(found) == expected_count else None


def cmd_seed(args: argparse.Namespace) -> int:
    demo_pw = None
    demo_pws = None
    gen_pws = bool(getattr(args, "generate_passwords", False))
    include_super = not bool(getattr(args, "no_demo_superadmin", False))

    if args.demo_users:
        if not gen_pws:
            per_role = _collect_per_role_env_passwords(include_super)
            if per_role:
                demo_pws = per_role
            else:
                env_var = args.password_env or "MINEGUARD_DEMO_PASSWORD"
                demo_pw = os.environ.get(env_var)
                if not demo_pw:
                    if args.password_env:
                        print(
                            f"Error: Environment variable '{args.password_env}' is not set or empty.",
                            file=sys.stderr,
                        )
                        return 1
                    gen_pws = True  # Default to unique cryptographically generated passwords

        if demo_pw:
            err = validate_password_strength(demo_pw)
            if err:
                print(f"Error: {err}", file=sys.stderr)
                return 1

    allow_demo = bool(getattr(args, "confirm_demo_mode", False) or getattr(args, "confirm_demo_seed", False))
    try:
        with session_scope() as db:
            result = seed_demo_data(
                db,
                include_demo_users=args.demo_users,
                demo_password=demo_pw,
                demo_passwords=demo_pws,
                generate_passwords=gen_pws,
                include_demo_superadmin=include_super,
                allow_demo=allow_demo,
            )
            creds = result.pop("provisioned_credentials", None)
            print(json.dumps(result, indent=2))
            if creds:
                creds_out = getattr(args, "credentials_out", None)
                if creds_out:
                    _write_credentials_file(creds_out, creds)
                    print(f"\nGenerated unique demo credentials written securely to: {creds_out} (do NOT commit).")
                else:
                    print("\nGenerated unique demo credentials (store securely; NOT logged to audit trail):")
                    for role_code, info in creds.items():
                        print(f"  {role_code:22s} | {info['email']:28s} | {info['password']}")
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_verify_demo(_args: argparse.Namespace) -> int:
    with session_scope() as db:
        report = verify_demo_data(db)
        print(json.dumps(report, indent=2))
        return 0 if report["verified"] else 1


def cmd_rotate_demo_passwords(args: argparse.Namespace) -> int:
    try:
        with session_scope() as db:
            rotated = rotate_demo_passwords(db)
            if not rotated:
                print("No @mineguard.demo accounts found to rotate.", file=sys.stderr)
                return 1
            if args.credentials_out:
                _write_credentials_file(args.credentials_out, rotated)
                print(f"Rotated {len(rotated)} demo passwords and wrote credentials to: {args.credentials_out}")
            else:
                print(f"Rotated {len(rotated)} demo account passwords (active sessions revoked):")
                for role_code, info in rotated.items():
                    print(f"  {role_code:22s} | {info['email']:28s} | {info['password']}")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_set_demo_status(args: argparse.Namespace, active: bool) -> int:
    with session_scope() as db:
        result = set_demo_users_status(db, active=active)
        print(json.dumps(result, indent=2))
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


def _add_seed_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--demo-users", action="store_true", help="Create all 7 @mineguard.demo role accounts & full workflows")
    p.add_argument("--generate-passwords", action="store_true", help="Generate unique random Argon2id password per demo role")
    p.add_argument("--no-demo-superadmin", action="store_true", help="Skip creating admin@mineguard.demo")
    p.add_argument("--include-demo-superadmin", action="store_true", help="Create admin@mineguard.demo (enabled by default with --demo-users)")
    p.add_argument(
        "--password-env",
        help="Optional env var holding a shared demo password (otherwise unique random passwords or per-role MINEGUARD_DEMO_PW_* env vars are used)",
    )
    p.add_argument("--credentials-out", help="Optional local gitignored file path to write generated credentials")
    p.add_argument("--confirm-demo-seed", action="store_true", help="Explicitly confirm demo seeding in non-production environments")
    p.add_argument("--confirm-demo-mode", action="store_true", help="Alias for --confirm-demo-seed")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MineGuard Nexus Administrative CLI",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-superadmin", help="Create the initial Super Administrator account", allow_abbrev=False)
    p_init.add_argument("--email", required=True, help="Super Admin email address")
    p_init.add_argument("--name", required=True, help="Super Admin full name")
    p_init.add_argument("--employee-code", default="EMP-ADMIN-001", help="Employee code")
    p_init.add_argument("--password-env", help="Optional env var holding the password (otherwise prompted interactively)")
    p_init.add_argument("--force", action="store_true", help="Allow creating another Super Admin")

    sub.add_parser("seed-rbac", help="Synchronize the 7 system roles and 35 permissions (safe in production)", allow_abbrev=False)

    p_seed_demo = sub.add_parser(
        "seed-demo",
        help="Idempotently seed the 3-mine, 7-role demonstration environment (requires ENABLE_DEMO_SEED=true)",
        allow_abbrev=False,
    )
    _add_seed_args(p_seed_demo)

    p_seed = sub.add_parser("seed", help="Alias for seed-demo", allow_abbrev=False)
    _add_seed_args(p_seed)

    sub.add_parser("verify-demo", help="Verify seeded demonstration data counts and 7 role account assignments", allow_abbrev=False)

    p_rot = sub.add_parser("rotate-demo-passwords", help="Rotate unique random passwords for all demo accounts", allow_abbrev=False)
    p_rot.add_argument("--credentials-out", help="Optional local gitignored file path to write rotated credentials")

    sub.add_parser("disable-demo-users", help="Deactivate all demo accounts and revoke their refresh tokens", allow_abbrev=False)
    sub.add_parser("enable-demo-users", help="Re-activate all demo accounts", allow_abbrev=False)

    p_cleanup = sub.add_parser(
        "cleanup-demo",
        help="Safely remove ONLY demo-flagged records and demo users while preserving real operational data",
        allow_abbrev=False,
    )
    p_cleanup.add_argument("--dry-run", action="store_true", help="Preview demo records to be removed without deleting")
    p_cleanup.add_argument("--yes", action="store_true", help="Confirm deletion of demo-flagged records")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "init-superadmin":
        return cmd_init_superadmin(args)
    if args.command == "seed-rbac":
        return cmd_seed_rbac(args)
    if args.command in ("seed", "seed-demo"):
        return cmd_seed(args)
    if args.command == "verify-demo":
        return cmd_verify_demo(args)
    if args.command == "rotate-demo-passwords":
        return cmd_rotate_demo_passwords(args)
    if args.command == "disable-demo-users":
        return cmd_set_demo_status(args, active=False)
    if args.command == "enable-demo-users":
        return cmd_set_demo_status(args, active=True)
    if args.command == "cleanup-demo":
        return cmd_cleanup_demo(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
