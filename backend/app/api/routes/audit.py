from datetime import date, datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import CurrentUserContext, require_permissions
from app.core.database import get_db
from app.models import AuditLog, User

router = APIRouter(prefix="/audit", tags=["Audit Trail"])


@router.get("/logs")
def list_audit_logs(
    entity_type: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    mine_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    ctx: CurrentUserContext = Depends(require_permissions("audit:view")),
    db: Session = Depends(get_db),
):
    """Immutable audit log read endpoint. No update or delete operations exist."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to.",
        )

    stmt = select(AuditLog).options(selectinload(AuditLog.actor).selectinload(User.mine))
    scope_stmt = select(AuditLog.entity_type).distinct()

    if not ctx.is_super_admin:
        if mine_id and mine_id != ctx.user.mine_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-mine audit trail access is prohibited.",
            )
        if ctx.user.mine_id is not None:
            mine_cond = AuditLog.actor.has(User.mine_id == ctx.user.mine_id)
            stmt = stmt.where(mine_cond)
            scope_stmt = scope_stmt.where(mine_cond)
        else:
            stmt = stmt.where(AuditLog.user_id == ctx.user.id)
            scope_stmt = scope_stmt.where(AuditLog.user_id == ctx.user.id)
    elif mine_id:
        mine_cond = AuditLog.actor.has(User.mine_id == mine_id)
        stmt = stmt.where(mine_cond)
        scope_stmt = scope_stmt.where(mine_cond)

    if entity_type and entity_type.strip():
        stmt = stmt.where(AuditLog.entity_type == entity_type.strip())
    if action and action.strip():
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                AuditLog.action.ilike(term),
                AuditLog.entity_type.ilike(term),
                AuditLog.entity_id.ilike(term),
                AuditLog.ip_address.ilike(term),
                AuditLog.actor.has(
                    or_(
                        User.full_name.ilike(term),
                        User.email.ilike(term),
                    )
                ),
            )
        )
    if date_from:
        start_dt = datetime(date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc)
        stmt = stmt.where(AuditLog.created_at >= start_dt)
    if date_to:
        end_dt = datetime(date_to.year, date_to.month, date_to.day, tzinfo=timezone.utc) + timedelta(days=1)
        stmt = stmt.where(AuditLog.created_at < end_dt)

    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc())).all()
    available_entity_types = sorted(
        et for et in db.scalars(scope_stmt).all() if et
    )
    total = len(rows)
    start = (page - 1) * page_size
    return {
        "items": [
            {
                "id": str(r.id),
                "user_id": str(r.user_id) if r.user_id else None,
                "actor_name": r.actor.full_name if r.actor else "System / CLI",
                "actor_email": r.actor.email if r.actor else None,
                "actor_mine_id": str(r.actor.mine_id) if (r.actor and r.actor.mine_id) else None,
                "actor_mine_name": r.actor.mine.name if (r.actor and r.actor.mine) else None,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "previous_state": r.previous_state,
                "new_state": r.new_state,
                "metadata": r.metadata_json,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows[start : start + page_size]
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "available_entity_types": available_entity_types,
    }
