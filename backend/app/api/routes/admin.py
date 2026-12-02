from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, get_current_user_ctx, is_demo_user, require_permissions
from app.core.database import get_db
from app.core.rbac import PRIVILEGED_ROLES
from app.core.security import hash_password, validate_password_strength
from app.models import (
    Department,
    Mine,
    MineLocation,
    Permission,
    Role,
    SystemSetting,
    User,
    UserRole,
)
from app.schemas.org import (
    AdminUserCreate,
    AdminUserUpdate,
    DepartmentCreate,
    DepartmentUpdate,
    MineCreate,
    MineLocationCreate,
    MineLocationUpdate,
    MineUpdate,
    SystemSettingUpdate,
)
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/admin", tags=["Administration"])


def _serialize_mine(m: Mine) -> dict:
    return {
        "id": str(m.id),
        "code": m.code,
        "name": m.name,
        "mine_type": m.mine_type,
        "state": m.state,
        "district": m.district,
        "license_number": m.license_number,
        "status": m.status,
        "is_demo": m.is_demo,
    }


def _serialize_department(d: Department) -> dict:
    return {
        "id": str(d.id),
        "mine_id": str(d.mine_id),
        "code": d.code,
        "name": d.name,
        "description": d.description,
        "is_active": d.is_active,
    }


def _serialize_location(loc: MineLocation) -> dict:
    return {
        "id": str(loc.id),
        "mine_id": str(loc.mine_id),
        "department_id": str(loc.department_id) if loc.department_id else None,
        "code": loc.code,
        "name": loc.name,
        "zone_type": loc.zone_type,
        "depth_level_m": loc.depth_level_m,
        "risk_classification": loc.risk_classification,
        "is_active": loc.is_active,
    }


def _serialize_user(u: User) -> dict:
    return {
        "id": str(u.id),
        "email": u.email,
        "full_name": u.full_name,
        "phone": u.phone,
        "employee_code": u.employee_code,
        "status": u.status,
        "mine_id": str(u.mine_id) if u.mine_id else None,
        "mine_name": u.mine.name if u.mine else None,
        "department_id": str(u.department_id) if u.department_id else None,
        "department_name": u.department.name if u.department else None,
        "assigned_location_id": str(u.assigned_location_id) if u.assigned_location_id else None,
        "location_name": u.assigned_location.name if u.assigned_location else None,
        "roles": sorted({r.code for r in u.roles}),
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "created_at": u.created_at.isoformat(),
    }


def _validate_org_assignment(
    db: Session,
    *,
    role_codes: set[str],
    mine_id: Optional[uuid.UUID],
    department_id: Optional[uuid.UUID],
    location_id: Optional[uuid.UUID],
) -> None:
    """Validate mine/department/location FK existence, consistency, and operational scope."""
    is_super = "super_admin" in role_codes
    if not is_super:
        if mine_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Operational roles must be assigned to a mine_id.",
            )
        if department_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Operational roles must be assigned to a department_id.",
            )

    if mine_id is not None and db.get(Mine, mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")

    if department_id is not None:
        dept = db.get(Department, department_id)
        if dept is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid department_id.")
        if mine_id is None or dept.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected department does not belong to the specified mine.",
            )

    if location_id is not None:
        loc = db.get(MineLocation, location_id)
        if loc is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid assigned_location_id.")
        if mine_id is None or loc.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected location does not belong to the specified mine.",
            )


@router.get("/mines")
def list_mines(
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    stmt = select(Mine).order_by(Mine.code)
    if not ctx.is_super_admin and ctx.user.mine_id:
        stmt = stmt.where(Mine.id == ctx.user.mine_id)
    mines = db.scalars(stmt).all()
    return [_serialize_mine(m) for m in mines]


@router.post("/mines", status_code=status.HTTP_201_CREATED)
def create_mine(
    payload: MineCreate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.scalar(select(Mine).where(Mine.code == code)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Mine code already exists.")

    m = Mine(
        code=code,
        name=payload.name.strip(),
        mine_type=payload.mine_type,
        state=payload.state.strip(),
        district=payload.district.strip(),
        license_number=payload.license_number.strip() if payload.license_number else None,
        is_demo=False,
    )
    db.add(m)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="mine_created",
        entity_type="mine",
        entity_id=str(m.id),
        new_state={"code": m.code, "name": m.name, "mine_type": m.mine_type, "status": m.status},
    )
    db.commit()
    return _serialize_mine(m)


@router.patch("/mines/{mine_id}")
def update_mine(
    mine_id: uuid.UUID,
    payload: MineUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    m = db.get(Mine, mine_id)
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mine not found.")

    prev = {"name": m.name, "mine_type": m.mine_type, "state": m.state, "district": m.district, "status": m.status}
    if payload.name is not None:
        m.name = payload.name.strip()
    if payload.mine_type is not None:
        m.mine_type = payload.mine_type
    if payload.state is not None:
        m.state = payload.state.strip()
    if payload.district is not None:
        m.district = payload.district.strip()
    if payload.license_number is not None:
        m.license_number = payload.license_number.strip() or None
    if payload.status is not None:
        m.status = payload.status

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="mine_updated",
        entity_type="mine",
        entity_id=str(m.id),
        previous_state=prev,
        new_state={"name": m.name, "mine_type": m.mine_type, "state": m.state, "district": m.district, "status": m.status},
    )
    db.commit()
    return _serialize_mine(m)


@router.get("/departments")
def list_departments(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    stmt = select(Department).order_by(Department.name)
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view departments belonging to another mine.",
            )
        stmt = stmt.where(Department.mine_id == ctx.user.mine_id)
    elif mine_id:
        stmt = stmt.where(Department.mine_id == mine_id)
    rows = db.scalars(stmt).all()
    return [_serialize_department(d) for d in rows]


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    if db.get(Mine, payload.mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")

    code = payload.code.strip().upper()
    existing = db.scalar(
        select(Department).where(Department.mine_id == payload.mine_id, Department.code == code)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Department code '{code}' already exists in this mine.",
        )

    d = Department(
        mine_id=payload.mine_id,
        code=code,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
    )
    db.add(d)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="department_created",
        entity_type="department",
        entity_id=str(d.id),
        new_state={"mine_id": str(d.mine_id), "code": d.code, "name": d.name, "is_active": d.is_active},
    )
    db.commit()
    return _serialize_department(d)


@router.patch("/departments/{department_id}")
def update_department(
    department_id: uuid.UUID,
    payload: DepartmentUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    d = db.get(Department, department_id)
    if d is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    prev = {"code": d.code, "name": d.name, "is_active": d.is_active}
    if payload.code is not None:
        new_code = payload.code.strip().upper()
        if new_code != d.code:
            dup = db.scalar(
                select(Department).where(Department.mine_id == d.mine_id, Department.code == new_code)
            )
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Department code '{new_code}' already exists in this mine.",
                )
            d.code = new_code
    if payload.name is not None:
        d.name = payload.name.strip()
    if payload.description is not None:
        d.description = payload.description.strip() or None
    if payload.is_active is not None:
        d.is_active = payload.is_active

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="department_updated",
        entity_type="department",
        entity_id=str(d.id),
        previous_state=prev,
        new_state={"code": d.code, "name": d.name, "is_active": d.is_active},
    )
    db.commit()
    return _serialize_department(d)


@router.get("/locations")
def list_locations(
    mine_id: Optional[uuid.UUID] = Query(default=None),
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    stmt = select(MineLocation).order_by(MineLocation.code)
    if not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot view locations belonging to another mine.",
            )
        stmt = stmt.where(MineLocation.mine_id == ctx.user.mine_id)
    elif mine_id:
        stmt = stmt.where(MineLocation.mine_id == mine_id)
    rows = db.scalars(stmt).all()
    return [_serialize_location(l) for l in rows]


@router.post("/locations", status_code=status.HTTP_201_CREATED)
def create_location(
    payload: MineLocationCreate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    if db.get(Mine, payload.mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if payload.department_id is not None:
        dept = db.get(Department, payload.department_id)
        if dept is None or dept.mine_id != payload.mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )

    code = payload.code.strip().upper()
    existing = db.scalar(
        select(MineLocation).where(MineLocation.mine_id == payload.mine_id, MineLocation.code == code)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Location code '{code}' already exists in this mine.",
        )

    loc = MineLocation(
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        code=code,
        name=payload.name.strip(),
        zone_type=payload.zone_type.strip(),
        depth_level_m=payload.depth_level_m,
        risk_classification=payload.risk_classification,
    )
    db.add(loc)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="location_created",
        entity_type="mine_location",
        entity_id=str(loc.id),
        new_state={
            "mine_id": str(loc.mine_id),
            "department_id": str(loc.department_id) if loc.department_id else None,
            "code": loc.code,
            "name": loc.name,
            "risk_classification": loc.risk_classification,
        },
    )
    db.commit()
    return _serialize_location(loc)


@router.patch("/locations/{location_id}")
def update_location(
    location_id: uuid.UUID,
    payload: MineLocationUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:mines")),
    db: Session = Depends(get_db),
):
    loc = db.get(MineLocation, location_id)
    if loc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mine location not found.")

    prev = {
        "code": loc.code,
        "name": loc.name,
        "department_id": str(loc.department_id) if loc.department_id else None,
        "zone_type": loc.zone_type,
        "risk_classification": loc.risk_classification,
        "is_active": loc.is_active,
    }
    fields = payload.model_fields_set
    if "department_id" in fields:
        if payload.department_id is not None:
            dept = db.get(Department, payload.department_id)
            if dept is None or dept.mine_id != loc.mine_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid department_id or department does not belong to this mine.",
                )
        loc.department_id = payload.department_id
    if payload.code is not None:
        new_code = payload.code.strip().upper()
        if new_code != loc.code:
            dup = db.scalar(
                select(MineLocation).where(MineLocation.mine_id == loc.mine_id, MineLocation.code == new_code)
            )
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Location code '{new_code}' already exists in this mine.",
                )
            loc.code = new_code
    if payload.name is not None:
        loc.name = payload.name.strip()
    if payload.zone_type is not None:
        loc.zone_type = payload.zone_type.strip()
    if "depth_level_m" in fields:
        loc.depth_level_m = payload.depth_level_m
    if payload.risk_classification is not None:
        loc.risk_classification = payload.risk_classification
    if payload.is_active is not None:
        loc.is_active = payload.is_active

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="location_updated",
        entity_type="mine_location",
        entity_id=str(loc.id),
        previous_state=prev,
        new_state={
            "code": loc.code,
            "name": loc.name,
            "department_id": str(loc.department_id) if loc.department_id else None,
            "zone_type": loc.zone_type,
            "risk_classification": loc.risk_classification,
            "is_active": loc.is_active,
        },
    )
    db.commit()
    return _serialize_location(loc)


@router.get("/roles")
def list_roles(
    ctx: CurrentUserContext = Depends(require_permissions("admin:roles")),
    db: Session = Depends(get_db),
):
    roles = db.scalars(select(Role).options(selectinload(Role.permissions)).order_by(Role.code)).all()
    perms = db.scalars(select(Permission).order_by(Permission.module, Permission.code)).all()
    return {
        "roles": [
            {
                "id": str(r.id),
                "code": r.code,
                "name": r.name,
                "description": r.description,
                "permissions": sorted([p.code for p in r.permissions]),
            }
            for r in roles
        ],
        "permissions": [
            {"id": str(p.id), "code": p.code, "name": p.name, "module": p.module} for p in perms
        ],
    }


@router.get("/assignable-users")
def list_assignable_users(
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    """Return active operational personnel in the user's mine scope for incident/action/inspection dropdowns."""
    assigner_perms = (
        "incidents:assign",
        "corrective_actions:create",
        "inspections:create",
        "compliance:manage_requirements",
        "compliance:review",
        "admin:users",
    )
    if not any(ctx.has_permission(p) for p in assigner_perms):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to enumerate assignable personnel.")
    stmt = (
        select(User)
        .options(selectinload(User.roles), selectinload(User.mine))
        .where(User.status == "active")
        .order_by(User.full_name)
    )
    if ctx.is_demo_user and not ctx.is_super_admin:
        # Strict demo isolation: demo accounts only see demo personnel in their own demo mine (never real Super Admins)
        stmt = stmt.where(
            User.mine_id == ctx.user.mine_id,
            or_(
                User.email.ilike("%@mineguard.demo"),
                User.email.ilike("%@demo.mineguard.example.com"),
                User.employee_code.ilike("DEMO-EMP-%"),
            ),
        )
    elif not ctx.is_super_admin and ctx.user.mine_id:
        stmt = stmt.where((User.mine_id == ctx.user.mine_id) | (User.mine_id.is_(None)))
    rows = db.scalars(stmt).all()
    if ctx.is_demo_user and not ctx.is_super_admin:
        rows = [u for u in rows if is_demo_user(u)]
    return [
        {
            "id": str(u.id),
            "full_name": u.full_name,
            "email": u.email,
            "roles": sorted({r.code for r in u.roles}),
        }
        for u in rows
    ]


@router.get("/users")
def list_users(
    ctx: CurrentUserContext = Depends(require_permissions("admin:users")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(User)
        .options(
            selectinload(User.roles),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .order_by(User.created_at.desc())
    ).all()
    return {"items": [_serialize_user(u) for u in rows], "total": len(rows)}


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminUserCreate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:users")),
    db: Session = Depends(get_db),
):
    role_set = set(payload.role_codes)
    if not ctx.is_super_admin and role_set.intersection(PRIVILEGED_ROLES):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only Super Administrators can assign privileged roles.")

    err = validate_password_strength(payload.password)
    if err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err)

    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists.")

    emp_code = payload.employee_code.strip().upper() if payload.employee_code else f"EMP-{uuid.uuid4().hex[:6].upper()}"
    if db.scalar(select(User).where(User.employee_code == emp_code)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Employee code '{emp_code}' already exists.")

    roles = db.scalars(select(Role).where(Role.code.in_(role_set))).all()
    if len(roles) != len(role_set):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more role_codes are invalid.")

    _validate_org_assignment(
        db,
        role_codes=role_set,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        location_id=payload.assigned_location_id,
    )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        employee_code=emp_code,
        status="active",
        is_verified=True,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        assigned_location_id=payload.assigned_location_id,
    )
    db.add(user)
    db.flush()

    for r in roles:
        db.add(UserRole(user_id=user.id, role_id=r.id, assigned_by=ctx.user.id))

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="admin_user_created",
        entity_type="user",
        entity_id=str(user.id),
        new_state={
            "email": email,
            "employee_code": emp_code,
            "roles": sorted(role_set),
            "mine_id": str(payload.mine_id) if payload.mine_id else None,
            "department_id": str(payload.department_id) if payload.department_id else None,
        },
    )
    db.commit()

    loaded = db.scalar(
        select(User)
        .options(
            selectinload(User.roles),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == user.id)
    )
    return _serialize_user(loaded)


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:users")),
    db: Session = Depends(get_db),
):
    user = db.scalar(
        select(User)
        .options(
            selectinload(User.roles),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    prev = {
        "status": user.status,
        "roles": sorted({r.code for r in user.roles}),
        "mine_id": str(user.mine_id) if user.mine_id else None,
        "department_id": str(user.department_id) if user.department_id else None,
    }
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.phone is not None:
        user.phone = payload.phone.strip() or None
    if payload.employee_code is not None:
        new_emp = payload.employee_code.strip().upper()
        if new_emp != user.employee_code:
            dup = db.scalar(select(User).where(User.employee_code == new_emp, User.id != user.id))
            if dup is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Employee code '{new_emp}' already exists.")
            user.employee_code = new_emp
    if payload.status is not None:
        if user.id == ctx.user.id and payload.status != "active":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot suspend or deactivate their own account.",
            )
        user.status = payload.status

    fields = payload.model_fields_set
    target_roles = set(payload.role_codes) if payload.role_codes is not None else {r.code for r in user.roles}
    target_mine = payload.mine_id if "mine_id" in fields else user.mine_id
    target_dept = payload.department_id if "department_id" in fields else user.department_id
    target_loc = payload.assigned_location_id if "assigned_location_id" in fields else user.assigned_location_id

    if payload.role_codes is not None:
        if len(payload.role_codes) == 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one role_code is required.")
        if user.id == ctx.user.id and ctx.is_super_admin and "super_admin" not in target_roles:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Super Administrators cannot remove their own super_admin role.",
            )
        if not ctx.is_super_admin and target_roles.intersection(PRIVILEGED_ROLES):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only Super Administrators can assign privileged roles.")
        roles = db.scalars(select(Role).where(Role.code.in_(target_roles))).all()
        if len(roles) != len(target_roles):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid role_codes.")
    else:
        roles = None

    if fields.intersection({"mine_id", "department_id", "assigned_location_id", "role_codes"}):
        _validate_org_assignment(
            db,
            role_codes=target_roles,
            mine_id=target_mine,
            department_id=target_dept,
            location_id=target_loc,
        )

    user.mine_id = target_mine
    user.department_id = target_dept
    user.assigned_location_id = target_loc

    if roles is not None:
        user.user_roles.clear()
        db.flush()
        for r in roles:
            db.add(UserRole(user_id=user.id, role_id=r.id, assigned_by=ctx.user.id))

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="admin_user_updated",
        entity_type="user",
        entity_id=str(user.id),
        previous_state=prev,
        new_state={
            "status": user.status,
            "roles": sorted(target_roles),
            "mine_id": str(user.mine_id) if user.mine_id else None,
            "department_id": str(user.department_id) if user.department_id else None,
        },
    )
    db.commit()
    db.refresh(user)
    loaded = db.scalar(
        select(User)
        .options(
            selectinload(User.roles),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == user.id)
    )
    return _serialize_user(loaded)


@router.get("/settings")
def list_settings(
    ctx: CurrentUserContext = Depends(require_permissions("admin:settings")),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(SystemSetting).order_by(SystemSetting.key)).all()
    return [
        {
            "key": r.key,
            "value_json": r.value_json,
            "description": r.description,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]


@router.put("/settings/{key}")
def upsert_setting(
    key: str,
    payload: SystemSettingUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("admin:settings")),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    prev = row.value_json if row else None
    if row is None:
        row = SystemSetting(key=key, value_json=payload.value_json, description=payload.description, updated_by=ctx.user.id)
        db.add(row)
    else:
        row.value_json = payload.value_json
        if payload.description is not None:
            row.description = payload.description
        row.updated_by = ctx.user.id

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="system_setting_updated",
        entity_type="system_setting",
        entity_id=key,
        previous_state=prev,
        new_state=payload.value_json,
    )
    db.commit()
    return {"key": row.key, "value_json": row.value_json}
