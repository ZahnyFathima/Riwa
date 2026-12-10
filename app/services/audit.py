import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog
from app.services.common import now_utc


def audit(
    db: Session,
    actor_user_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: uuid.UUID | None,
    data: dict[str, Any] | None = None,
) -> AuditLog:
    """Adds an audit row to the current transaction (committed with the change it records)."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        data=_jsonable(data or {}),
        at=now_utc(),
    )
    db.add(entry)
    return entry


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)
