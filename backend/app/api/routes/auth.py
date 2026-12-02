from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, get_client_ip, get_current_user_ctx, rate_limit_auth
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rbac import PUBLIC_REGISTRATION_ROLES
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    needs_rehash,
    validate_password_strength,
    verify_password,
)
from app.core.seed import DEMO_EMP_PREFIX, DEMO_ROLE_DIRECTORY, seed_rbac
from app.models import Department, Mine, RefreshToken, Role, User, UserRole, Worker
from app.schemas.auth import (
    DemoLoginRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserMeOut,
)
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/auth", tags=["Authentication"])


def build_user_me(user: User) -> UserMeOut:
    role_codes = sorted({r.code for r in user.roles})
    perm_codes = sorted({p.code for r in user.roles for p in r.permissions})
    return UserMeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        employee_code=user.employee_code,
        status=user.status,
        is_verified=user.is_verified,
        last_login_at=user.last_login_at,
        mine_id=user.mine_id,
        department_id=user.department_id,
        assigned_location_id=user.assigned_location_id,
        roles=role_codes,
        permissions=perm_codes,
        mine_name=user.mine.name if user.mine else None,
        department_name=user.department.name if user.department else None,
        location_name=user.assigned_location.name if user.assigned_location else None,
    )


def _issue_tokens(db: Session, user: User) -> TokenResponse:
    settings = get_settings()
    role_codes = sorted({r.code for r in user.roles})
    access_token = create_access_token(str(user.id), role_codes)
    refresh_token, jti, expires_at = create_refresh_token(str(user.id))
    db.add(
        RefreshToken(
            user_id=user.id,
            token_jti=jti,
            expires_at=expires_at,
            is_revoked=False,
        )
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=build_user_me(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    _: None = Depends(rate_limit_auth),
    db: Session = Depends(get_db),
):
    """Public registration — strictly assigns only the non-privileged 'worker' role."""
    pwd_error = validate_password_strength(payload.password)
    if pwd_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=pwd_error)

    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    role_map = seed_rbac(db)
    default_role_code = next(iter(PUBLIC_REGISTRATION_ROLES))
    worker_role = role_map[default_role_code]

    mine_id = payload.mine_id
    if mine_id is not None and db.get(Mine, mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    dept_id = payload.department_id
    if dept_id is not None:
        dept = db.get(Department, dept_id)
        if dept is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid department_id.")
        if mine_id is not None and dept.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected department does not belong to the specified mine.",
            )

    emp_code = f"WRK-{uuid.uuid4().hex[:6].upper()}"
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        phone=payload.phone,
        employee_code=emp_code,
        status="active",
        is_verified=True,
        mine_id=mine_id,
        department_id=dept_id,
    )
    db.add(user)
    db.flush()

    db.add(UserRole(user_id=user.id, role_id=worker_role.id, assigned_by=user.id))

    if mine_id is not None:
        db.add(
            Worker(
                user_id=user.id,
                employee_id=emp_code,
                full_name=user.full_name,
                designation="Registered Mine Worker",
                shift="day",
                mine_id=mine_id,
                department_id=dept_id,
                contact_number=payload.phone,
                status="active",
                is_demo=False,
            )
        )

    record_audit_log(
        db,
        user_id=user.id,
        action="user_registered",
        entity_type="user",
        entity_id=str(user.id),
        new_state={"email": email, "role": default_role_code},
        ip_address=get_client_ip(request),
    )
    db.commit()

    stmt = (
        select(User)
        .options(
            selectinload(User.roles).selectinload(Role.permissions),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == user.id)
    )
    loaded_user = db.scalar(stmt)
    tokens = _issue_tokens(db, loaded_user)
    db.commit()
    return tokens


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    _: None = Depends(rate_limit_auth),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    stmt = (
        select(User)
        .options(
            selectinload(User.roles).selectinload(Role.permissions),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.email == email)
    )
    user = db.scalar(stmt)
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account is currently '{user.status}'.",
        )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    user.last_login_at = datetime.now(timezone.utc)
    tokens = _issue_tokens(db, user)
    record_audit_log(
        db,
        user_id=user.id,
        action="user_login",
        entity_type="user",
        entity_id=str(user.id),
        metadata={"roles": sorted({r.code for r in user.roles})},
        ip_address=get_client_ip(request),
    )
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(
    payload: RefreshRequest,
    request: Request,
    _: None = Depends(rate_limit_auth),
    db: Session = Depends(get_db),
):
    try:
        claims = decode_token(payload.refresh_token)
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

    if claims.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type.")

    jti = claims.get("jti")
    sub = claims.get("sub")
    now = datetime.now(timezone.utc)
    token_row = db.scalar(select(RefreshToken).where(RefreshToken.token_jti == jti))
    if token_row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked.")

    if token_row.is_revoked:
        # Refresh token reuse detected: revoke all remaining active refresh tokens for this user
        active_rows = db.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == token_row.user_id,
                RefreshToken.is_revoked.is_(False),
            )
        ).all()
        for row in active_rows:
            row.is_revoked = True
            row.revoked_at = now
        record_audit_log(
            db,
            user_id=token_row.user_id,
            action="refresh_token_reuse_detected",
            entity_type="user",
            entity_id=str(token_row.user_id),
            metadata={"revoked_jti": jti, "sessions_revoked": len(active_rows)},
            ip_address=get_client_ip(request),
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has already been used or revoked. All sessions have been invalidated.",
        )

    exp_at = token_row.expires_at
    if exp_at.tzinfo is None:
        exp_at = exp_at.replace(tzinfo=timezone.utc)
    if exp_at < now:
        token_row.is_revoked = True
        token_row.revoked_at = now
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has expired.")

    token_row.is_revoked = True
    token_row.revoked_at = now

    user = db.scalar(
        select(User)
        .options(
            selectinload(User.roles).selectinload(Role.permissions),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == uuid.UUID(str(sub)))
    )
    if user is None or user.status != "active":
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is unavailable.")

    new_tokens = _issue_tokens(db, user)
    db.commit()
    return new_tokens


@router.post("/logout")
def logout(
    payload: LogoutRequest,
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    if payload.refresh_token:
        try:
            claims = decode_token(payload.refresh_token)
            jti = claims.get("jti")
            token_row = db.scalar(
                select(RefreshToken).where(
                    RefreshToken.token_jti == jti,
                    RefreshToken.user_id == ctx.user.id,
                )
            )
            if token_row and not token_row.is_revoked:
                token_row.is_revoked = True
                token_row.revoked_at = now
        except jwt.InvalidTokenError:
            pass
    else:
        rows = db.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == ctx.user.id,
                RefreshToken.is_revoked.is_(False),
            )
        ).all()
        for row in rows:
            row.is_revoked = True
            row.revoked_at = now

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="user_logout",
        entity_type="user",
        entity_id=str(ctx.user.id),
    )
    db.commit()
    return {"message": "Logged out successfully."}


@router.get("/me", response_model=UserMeOut)
def get_me(ctx: CurrentUserContext = Depends(get_current_user_ctx)):
    return build_user_me(ctx.user)


@router.get("/public-mines")
def list_public_mines(db: Session = Depends(get_db)):
    """Lightweight public mine/department list for worker registration dropdown."""
    mines = db.scalars(select(Mine).where(Mine.status == "active").order_by(Mine.name)).all()
    depts = db.scalars(select(Department).where(Department.is_active.is_(True)).order_by(Department.name)).all()
    return {
        "mines": [{"id": str(m.id), "code": m.code, "name": m.name} for m in mines],
        "departments": [{"id": str(d.id), "mine_id": str(d.mine_id), "code": d.code, "name": d.name} for d in depts],
    }


PUBLIC_DEMO_LOGIN_META: dict[str, dict[str, str]] = {
    "mine_manager": {
        "label": "Mine Manager",
        "description": "Oversee mine-wide KPIs, approvals, escalations, and departmental governance.",
    },
    "safety_officer": {
        "label": "Safety Officer",
        "description": "Review AI safety vision alerts, investigate incidents, and verify safety fixes.",
    },
    "environmental_officer": {
        "label": "Environmental Officer",
        "description": "Monitor gas & dust telemetry, acknowledge threshold breaches, and manage limits.",
    },
    "compliance_officer": {
        "label": "Compliance Officer",
        "description": "Track statutory filings, schedule inspections, and review compliance evidence.",
    },
    "site_supervisor": {
        "label": "Site Supervisor",
        "description": "Triage worker hazards, conduct zone inspections, and submit task evidence.",
    },
    "worker": {
        "label": "Worker",
        "description": "Report field hazards, track personal safety reports, and complete assigned tasks.",
    },
}

# Strict allowlist for public demo-login: Super Admin is NEVER permitted here.
PUBLIC_DEMO_ROLE_EMAILS: dict[str, str] = {
    entry["role"]: entry["email"]
    for entry in DEMO_ROLE_DIRECTORY
    if entry["role"] in PUBLIC_DEMO_LOGIN_META
}

DEMO_ENVIRONMENT_NOTICE = (
    "Demo Environment — You are accessing simulated mining operations data. "
    "Changes may be visible to other demo users."
)


@router.get("/demo-config")
def get_demo_login_config(db: Session = Depends(get_db)):
    """Controlled public demo-role directory (NEVER exposes Super Admin, passwords, or secrets)."""
    settings = get_settings()
    if not settings.ENABLE_DEMO_LOGIN_PANEL:
        return {"enabled": False, "label": None, "notice": None, "accounts": []}

    emails = list(PUBLIC_DEMO_ROLE_EMAILS.values())
    existing_users = {
        u.email: u
        for u in db.scalars(
            select(User).options(selectinload(User.mine), selectinload(User.roles)).where(User.email.in_(emails))
        ).all()
    }
    accounts = []
    for entry in DEMO_ROLE_DIRECTORY:
        role_code = entry["role"]
        if role_code not in PUBLIC_DEMO_ROLE_EMAILS:
            continue  # Explicitly exclude super_admin from public demo directory
        user_row = existing_users.get(entry["email"])
        if user_row is None or user_row.status != "active":
            continue
        if not (user_row.employee_code or "").upper().startswith(DEMO_EMP_PREFIX):
            continue
        if user_row.mine is None or not user_row.mine.is_demo:
            continue
        actual_roles = {r.code for r in user_row.roles}
        if "super_admin" in actual_roles or actual_roles != {role_code}:
            continue
        meta = PUBLIC_DEMO_LOGIN_META[role_code]
        accounts.append(
            {
                "role": role_code,
                "label": meta["label"],
                "description": meta["description"],
                "scope": entry["scope"],
            }
        )
    return {
        "enabled": True,
        "label": "DEMO ENVIRONMENT",
        "notice": DEMO_ENVIRONMENT_NOTICE,
        "accounts": accounts,
    }


@router.post("/demo-login", response_model=TokenResponse)
def demo_login(
    payload: DemoLoginRequest,
    request: Request,
    _: None = Depends(rate_limit_auth),
    db: Session = Depends(get_db),
):
    """Authenticate strictly as one of the 6 non-privileged demonstration accounts (NEVER Super Admin or real users)."""
    settings = get_settings()
    if not settings.ENABLE_DEMO_LOGIN_PANEL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public demonstration login is disabled in this environment.",
        )

    role_code = payload.role.strip().lower()
    if role_code == "super_admin" or role_code not in PUBLIC_DEMO_ROLE_EMAILS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected role is not permitted for public demonstration login.",
        )

    target_email = PUBLIC_DEMO_ROLE_EMAILS[role_code]
    stmt = (
        select(User)
        .options(
            selectinload(User.roles).selectinload(Role.permissions),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.email == target_email)
    )
    user = db.scalar(stmt)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demonstration account is not provisioned in this environment.",
        )
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This demonstration account is currently disabled.",
        )

    # Defense-in-depth invariants: verify designated demo metadata, demo mine binding, and zero privilege escalation
    emp_code = (user.employee_code or "").upper()
    role_codes = {r.code for r in user.roles}
    if (
        not emp_code.startswith(DEMO_EMP_PREFIX)
        or user.mine is None
        or not user.mine.is_demo
        or "super_admin" in role_codes
        or role_codes != {role_code}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account failed demonstration isolation verification.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    tokens = _issue_tokens(db, user)
    record_audit_log(
        db,
        user_id=user.id,
        action="demo_user_login",
        entity_type="user",
        entity_id=str(user.id),
        metadata={"role": role_code, "via": "demo_login"},
        ip_address=get_client_ip(request),
    )
    db.commit()
    return tokens
