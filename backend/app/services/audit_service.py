"""Immutable audit trail recording service."""

from typing import Any, Optional
import uuid

from sqlalchemy.orm import Session

from app.models.system import AuditLog


def record_audit_log(
    db: Session,
    *,
    user_id: Optional[uuid.UUID],
    action: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    previous_state: Optional[dict[str, Any]] = None,
    new_state: Optional[dict[str, Any]] = None,
    metadata: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        previous_state=previous_state,
        new_state=new_state,
        metadata_json=metadata,
        ip_address=ip_address,
    )
    db.add(entry)
    return entry
