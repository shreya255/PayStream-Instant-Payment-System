"""Publishes outbox events to the bus.

Rows are claimed for a short lease before publishing, so two publishers do not send the
same batch at once (on Oracle and PostgreSQL, SKIP LOCKED also lets them work on
different rows). A row is marked published only after the bus acknowledges it; a
failure leaves it for a retry with backoff, and after OUTBOX_MAX_ATTEMPTS it is parked
(dead_at) for an administrator. A publish that succeeded but whose acknowledgement was
lost is sent again: consumers deduplicate by event id.
"""

from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.events.bus import Outgoing, get_bus
from app.models import OutboxEvent, utcnow

LEASE = timedelta(seconds=60)


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(2**attempts, 300))


def publish_outbox(batch_size: int = 100) -> dict[str, int]:
    now = utcnow()
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None), OutboxEvent.dead_at.is_(None))
            .where(or_(OutboxEvent.next_attempt_at.is_(None), OutboxEvent.next_attempt_at <= now))
            .where(or_(OutboxEvent.claimed_until.is_(None), OutboxEvent.claimed_until < now))
            .order_by(OutboxEvent.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.claimed_until = now + LEASE
        batch = [Outgoing(r.event_id, r.topic, r.key, r.payload, r.correlation_id) for r in rows]
        ids = {r.event_id: r.id for r in rows}
        db.commit()
    if not batch:
        return {"published": 0, "failed": 0}

    delivered, errors = get_bus().publish(batch)  # no database transaction open

    with SessionLocal() as db:
        done = utcnow()
        for event_id, row_id in ids.items():
            row = db.get(OutboxEvent, row_id)
            row.claimed_until = None
            if event_id in delivered:
                row.published_at = done
                row.last_error = None
                continue
            row.attempts += 1
            row.last_error = errors.get(event_id, "not delivered")[:500]
            if row.attempts >= settings.outbox_max_attempts:
                row.dead_at = done
            else:
                row.next_attempt_at = done + _backoff(row.attempts)
        db.commit()
    return {"published": len(delivered), "failed": len(batch) - len(delivered)}


def drain(max_rounds: int = 50) -> int:
    """Publishes until nothing is left that can go now. For tests and scripts."""
    total = 0
    for _ in range(max_rounds):
        result = publish_outbox()
        total += result["published"]
        if result["published"] == 0:
            break
    return total


def backlog(db: Session) -> dict[str, int]:
    def count(*conds) -> int:
        return db.scalar(select(func.count()).select_from(OutboxEvent).where(*conds))

    return {
        "waiting": count(OutboxEvent.published_at.is_(None), OutboxEvent.dead_at.is_(None)),
        "retrying": count(
            OutboxEvent.published_at.is_(None),
            OutboxEvent.dead_at.is_(None),
            OutboxEvent.attempts > 0,
        ),
        "parked": count(OutboxEvent.dead_at.is_not(None)),
        "published": count(OutboxEvent.published_at.is_not(None)),
    }
