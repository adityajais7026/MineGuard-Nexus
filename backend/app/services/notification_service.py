"""Notification creation and real-time WebSocket dispatch."""

from typing import Iterable, Optional
import uuid

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import Notification, Role, User, UserRole
from app.websocket.manager import ws_manager


def find_users_by_roles_and_mine(
    db: Session,
    role_codes: Iterable[str],
    mine_id: Optional[uuid.UUID] = None,
) -> list[uuid.UUID]:
    """Return active user IDs holding any of role_codes scoped strictly to mine_id.

    Operational roles must match mine_id; only super_admin may match with mine_id=None
    when explicitly included in role_codes.
    """
    codes = list(role_codes)
    if not codes:
        return []
    stmt = (
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(User.status == "active", Role.code.in_(codes))
    )
    if mine_id is not None:
        if "super_admin" in codes:
            stmt = stmt.where(
                or_(
                    User.mine_id == mine_id,
                    and_(Role.code == "super_admin", User.mine_id.is_(None)),
                )
            )
        else:
            stmt = stmt.where(User.mine_id == mine_id)
    return list(dict.fromkeys(db.scalars(stmt).all()))


async def notify_users(
    db: Session,
    *,
    user_ids: Iterable[uuid.UUID],
    event_type: str,
    priority: str,
    title: str,
    message: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
) -> list[Notification]:
    created: list[Notification] = []
    unique_ids = list(dict.fromkeys(user_ids))
    for uid in unique_ids:
        notif = Notification(
            user_id=uid,
            event_type=event_type,
            priority=priority,
            title=title,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        db.add(notif)
        created.append(notif)
    db.flush()

    for notif in created:
        await ws_manager.send_to_user(
            notif.user_id,
            {
                "type": "notification",
                "data": {
                    "id": str(notif.id),
                    "event_type": notif.event_type,
                    "priority": notif.priority,
                    "title": notif.title,
                    "message": notif.message,
                    "entity_type": notif.entity_type,
                    "entity_id": notif.entity_id,
                    "is_read": notif.is_read,
                    "read_at": notif.read_at.isoformat() if notif.read_at else None,
                    "created_at": notif.created_at.isoformat() if notif.created_at else None,
                },
            },
        )
    return created
