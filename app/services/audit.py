"""The audit log: who did what, from where, with what result.

Rows are added to the caller's session and commit with the change they describe. When the
change is refused (a wrong PIN, a denied admin call), record_now() writes the row in its
own short transaction, after the caller's has ended.

Never put secrets here. Details are filtered: any key that looks like a password, PIN,
token, secret or ticket is dropped before anything is stored.
"""

import json

from fastapi import Request
from sqlalchemy.orm import Session

from app.context import get_correlation_id
from app.models import AuditLog

_SECRET_WORDS = ("password", "pin", "token", "secret", "ticket", "cookie", "authorization")


def _clean(details: dict | None) -> str | None:
    if not details:
        return None
    safe = {
        k: v for k, v in details.items() if not any(word in k.lower() for word in _SECRET_WORDS)
    }
    return json.dumps(safe, default=str, separators=(",", ":"))[:1000] if safe else None


def client_ip(request: Request | None) -> str | None:
    if request is None or request.client is None:
        return None
    return request.client.host[:45]


def record(
    db: Session,
    action: str,
    outcome: str = "success",
    *,
    actor_user_id: int | None = None,
    target_type: str | None = None,
    target_id: object | None = None,
    request: Request | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            action=action[:64],
            outcome=outcome[:16],
            target_type=target_type,
            target_id=None if target_id is None else str(target_id)[:64],
            ip=client_ip(request),
            correlation_id=get_correlation_id(),
            details=_clean(details),
        )
    )


def record_now(action: str, outcome: str, **kwargs) -> None:
    """Writes one row in its own transaction. Call only when no other is open."""
    from app.db import SessionLocal

    with SessionLocal() as db:
        record(db, action, outcome, **kwargs)
        db.commit()
