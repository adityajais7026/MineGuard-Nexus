from datetime import datetime, timezone
import json
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserContext, get_current_user_ctx
from app.core.database import get_db
from app.core.security import decode_token
from app.models import Notification, User
from app.websocket.manager import ws_manager

router = APIRouter(tags=["Notifications"])


@router.get("/notifications")
def list_notifications(
    unread_only: bool = Query(default=False),
    priority: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    stmt = select(Notification).where(Notification.user_id == ctx.user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    if priority:
        stmt = stmt.where(Notification.priority == priority)
    if event_type:
        stmt = stmt.where(Notification.event_type == event_type)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit)).all()
    unread_count = (
        db.scalar(
            select(func.count(Notification.id)).where(
                Notification.user_id == ctx.user.id, Notification.is_read.is_(False)
            )
        )
        or 0
    )
    return {
        "unread_count": unread_count,
        "total": total,
        "items": [
            {
                "id": str(n.id),
                "event_type": n.event_type,
                "priority": n.priority,
                "title": n.title,
                "message": n.message,
                "entity_type": n.entity_type,
                "entity_id": n.entity_id,
                "is_read": n.is_read,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in items
        ],
    }


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: uuid.UUID,
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    notif = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == ctx.user.id,
        )
    )
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": str(notif.id), "is_read": True}


@router.post("/notifications/read-all")
def mark_all_read(
    ctx: CurrentUserContext = Depends(get_current_user_ctx),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Notification).where(Notification.user_id == ctx.user.id, Notification.is_read.is_(False))
    ).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.is_read = True
        row.read_at = now
    db.commit()
    return {"marked_read": len(rows)}


def _authenticate_websocket_user(websocket: WebSocket, token: str) -> tuple[Optional[uuid.UUID], Optional[int]]:
    """Validate access JWT and active user using a short-lived DB session closed immediately."""
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            return None, 4001
        user_id = uuid.UUID(str(payload.get("sub")))
    except (jwt.InvalidTokenError, ValueError):
        return None, 4001

    db_provider = websocket.app.dependency_overrides.get(get_db, get_db)
    db_gen = db_provider()
    try:
        db = next(db_gen)
        user = db.get(User, user_id)
        is_active = user is not None and user.status == "active"
    finally:
        db_gen.close()

    if not is_active:
        return None, 4003
    return user_id, None


@router.websocket("/ws/notifications")
async def notifications_websocket(websocket: WebSocket, token: str = Query(...)):
    user_id, close_code = _authenticate_websocket_user(websocket, token)
    if close_code is not None or user_id is None:
        await websocket.close(code=close_code or 4001)
        return

    await ws_manager.connect(user_id, websocket)
    try:
        await websocket.send_text(json.dumps({"type": "connected", "user_id": str(user_id)}))
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        ws_manager.disconnect(user_id, websocket)
    except Exception:
        ws_manager.disconnect(user_id, websocket)
