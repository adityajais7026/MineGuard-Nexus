from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import Department, Mine, MineLocation, User, Worker
from app.schemas.org import WorkerCreate, WorkerOut, WorkerUpdate
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/workforce", tags=["Workforce Management"])


def _validate_worker_refs(
    db: Session,
    *,
    mine_id: uuid.UUID,
    department_id: Optional[uuid.UUID],
    location_id: Optional[uuid.UUID],
    user_id: Optional[uuid.UUID],
    exclude_worker_id: Optional[uuid.UUID] = None,
) -> None:
    if db.get(Mine, mine_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mine_id.")
    if department_id is not None:
        dept = db.get(Department, department_id)
        if dept is None or dept.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid department_id or department does not belong to the specified mine.",
            )
    if location_id is not None:
        loc = db.get(MineLocation, location_id)
        if loc is None or loc.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid location_id or location does not belong to the specified mine.",
            )
    if user_id is not None:
        linked_user = db.get(User, user_id)
        if linked_user is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid user_id.")
        if linked_user.mine_id is not None and linked_user.mine_id != mine_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linked user account belongs to a different mine.",
            )
        dup_stmt = select(Worker).where(Worker.user_id == user_id)
        if exclude_worker_id is not None:
            dup_stmt = dup_stmt.where(Worker.id != exclude_worker_id)
        if db.scalar(dup_stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This user account is already linked to another worker profile.",
            )


def _serialize_worker(w: Worker, include_personal: bool) -> WorkerOut:
    return WorkerOut(
        id=w.id,
        user_id=w.user_id,
        employee_id=w.employee_id,
        full_name=w.full_name,
        designation=w.designation,
        shift=w.shift,
        mine_id=w.mine_id,
        department_id=w.department_id,
        location_id=w.location_id,
        contact_number=w.contact_number if include_personal else None,
        emergency_contact=w.emergency_contact if include_personal else None,
        safety_training_valid_until=w.safety_training_valid_until,
        medical_fitness_status=w.medical_fitness_status if include_personal else "restricted",
        status=w.status,
        is_demo=w.is_demo,
        mine_name=w.mine.name if w.mine else None,
        department_name=w.department.name if w.department else None,
        location_name=w.location.name if w.location else None,
    )


@router.get("")
def list_workforce(
    search: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    department_id: Optional[uuid.UUID] = Query(default=None),
    shift: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    ctx: CurrentUserContext = Depends(require_permissions("workforce:view")),
    db: Session = Depends(get_db),
):
    stmt = select(Worker).options(
        selectinload(Worker.mine),
        selectinload(Worker.department),
        selectinload(Worker.location),
    )

    if ctx.is_worker_only:
        stmt = stmt.where(Worker.user_id == ctx.user.id)
    elif not ctx.is_super_admin and ctx.user.mine_id is not None:
        if mine_id is not None and mine_id != ctx.user.mine_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view workforce of another mine.")
        stmt = stmt.where(Worker.mine_id == ctx.user.mine_id)
    elif mine_id is not None:
        stmt = stmt.where(Worker.mine_id == mine_id)

    if department_id is not None:
        stmt = stmt.where(Worker.department_id == department_id)
    if shift:
        stmt = stmt.where(Worker.shift == shift)
    if status_filter:
        stmt = stmt.where(Worker.status == status_filter)

    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(Worker.full_name.ilike(like), Worker.employee_id.ilike(like), Worker.designation.ilike(like)))

    include_personal = ctx.is_super_admin or ctx.has_any_role(["mine_manager", "safety_officer"]) or ctx.is_worker_only
    rows = db.scalars(stmt.order_by(Worker.employee_id)).all()
    return {"items": [_serialize_worker(r, include_personal) for r in rows], "total": len(rows)}


@router.post("", response_model=WorkerOut, status_code=status.HTTP_201_CREATED)
def create_worker(
    payload: WorkerCreate,
    ctx: CurrentUserContext = Depends(require_permissions("workforce:manage")),
    db: Session = Depends(get_db),
):
    if not ctx.is_super_admin and ctx.user.mine_id is not None and payload.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot create workforce profiles for another mine.",
        )

    emp_id = payload.employee_id.strip().upper()
    if db.scalar(select(Worker).where(Worker.employee_id == emp_id)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Employee ID already exists.")

    _validate_worker_refs(
        db,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        location_id=payload.location_id,
        user_id=payload.user_id,
    )

    w = Worker(
        user_id=payload.user_id,
        employee_id=emp_id,
        full_name=payload.full_name.strip(),
        designation=payload.designation.strip(),
        shift=payload.shift,
        mine_id=payload.mine_id,
        department_id=payload.department_id,
        location_id=payload.location_id,
        contact_number=payload.contact_number.strip() if payload.contact_number else None,
        emergency_contact=payload.emergency_contact.strip() if payload.emergency_contact else None,
        safety_training_valid_until=payload.safety_training_valid_until,
        medical_fitness_status=payload.medical_fitness_status,
        status="active",
        is_demo=False,
    )
    db.add(w)
    db.flush()
    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="worker_created",
        entity_type="worker",
        entity_id=str(w.id),
        new_state={
            "employee_id": w.employee_id,
            "designation": w.designation,
            "mine_id": str(w.mine_id),
            "department_id": str(w.department_id) if w.department_id else None,
            "user_id": str(w.user_id) if w.user_id else None,
        },
    )
    db.commit()

    loaded = db.scalar(
        select(Worker)
        .options(selectinload(Worker.mine), selectinload(Worker.department), selectinload(Worker.location))
        .where(Worker.id == w.id)
    )
    return _serialize_worker(loaded, True)


@router.patch("/{worker_id}", response_model=WorkerOut)
def update_worker(
    worker_id: uuid.UUID,
    payload: WorkerUpdate,
    ctx: CurrentUserContext = Depends(require_permissions("workforce:manage")),
    db: Session = Depends(get_db),
):
    w = db.get(Worker, worker_id)
    if w is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker profile not found.")
    if not ctx.is_super_admin and ctx.user.mine_id is not None and w.mine_id != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify workforce profiles belonging to another mine.",
        )

    prev = {
        "designation": w.designation,
        "shift": w.shift,
        "mine_id": str(w.mine_id),
        "department_id": str(w.department_id) if w.department_id else None,
        "location_id": str(w.location_id) if w.location_id else None,
        "user_id": str(w.user_id) if w.user_id else None,
        "medical_fitness_status": w.medical_fitness_status,
        "status": w.status,
    }

    fields = payload.model_fields_set
    target_mine = payload.mine_id if ("mine_id" in fields and payload.mine_id is not None) else w.mine_id
    if not ctx.is_super_admin and ctx.user.mine_id is not None and target_mine != ctx.user.mine_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot transfer workforce profile to another mine.",
        )

    target_dept = payload.department_id if "department_id" in fields else w.department_id
    target_loc = payload.location_id if "location_id" in fields else w.location_id
    target_user = payload.user_id if "user_id" in fields else w.user_id

    if fields.intersection({"mine_id", "department_id", "location_id", "user_id"}):
        _validate_worker_refs(
            db,
            mine_id=target_mine,
            department_id=target_dept,
            location_id=target_loc,
            user_id=target_user,
            exclude_worker_id=w.id,
        )

    w.mine_id = target_mine
    w.department_id = target_dept
    w.location_id = target_loc
    w.user_id = target_user

    if payload.full_name is not None:
        w.full_name = payload.full_name.strip()
    if payload.designation is not None:
        w.designation = payload.designation.strip()
    if payload.shift is not None:
        w.shift = payload.shift
    if "contact_number" in fields:
        w.contact_number = payload.contact_number.strip() if payload.contact_number else None
    if "emergency_contact" in fields:
        w.emergency_contact = payload.emergency_contact.strip() if payload.emergency_contact else None
    if "safety_training_valid_until" in fields:
        w.safety_training_valid_until = payload.safety_training_valid_until
    if payload.medical_fitness_status is not None:
        w.medical_fitness_status = payload.medical_fitness_status
    if payload.status is not None:
        w.status = payload.status

    record_audit_log(
        db,
        user_id=ctx.user.id,
        action="worker_updated",
        entity_type="worker",
        entity_id=str(w.id),
        previous_state=prev,
        new_state={
            "designation": w.designation,
            "shift": w.shift,
            "mine_id": str(w.mine_id),
            "department_id": str(w.department_id) if w.department_id else None,
            "location_id": str(w.location_id) if w.location_id else None,
            "user_id": str(w.user_id) if w.user_id else None,
            "medical_fitness_status": w.medical_fitness_status,
            "status": w.status,
        },
    )
    db.commit()

    loaded = db.scalar(
        select(Worker)
        .options(selectinload(Worker.mine), selectinload(Worker.department), selectinload(Worker.location))
        .where(Worker.id == w.id)
    )
    return _serialize_worker(loaded, True)
