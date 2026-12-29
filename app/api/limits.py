"""Rate limits, counted in the shared store (Redis when configured).

Fixed windows per action and subject: per IP for anonymous calls, per user once signed
in. Subjects are hashed, so the store never holds emails or addresses in its keys.
"""

import hashlib

from fastapi import HTTPException, Request

from app.config import RATE_LIMITS, settings
from app.infra.store import store


def subject_for(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:32]


def enforce(action: str, *parts: object) -> None:
    if not settings.rate_limit_enabled:
        return
    limit, window = RATE_LIMITS[action]
    allowed, retry_after = store.hit(action, subject_for(*parts), limit, window)
    if not allowed:
        raise HTTPException(
            429,
            f"Too many requests. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


def ip_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"
