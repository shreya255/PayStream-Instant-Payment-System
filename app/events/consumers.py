"""Running event consumers safely when events can arrive more than once.

process() handles one event for one consumer:

1. The event must match its schema, or it goes straight to the dead-letter queue.
2. If this consumer already processed this event id, it is skipped (idempotency).
3. The handler's database changes and the "processed" mark commit together, so a crash
   either keeps both or neither; a redelivery then finds the mark, or redoes the work.
4. A failing handler is retried with backoff, then dead-lettered for later retries.

Anything a handler does outside the database (a WebSocket push, an email) runs after
that commit, and must tolerate being repeated.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.context import reset_correlation_id, set_correlation_id
from app.db import SessionLocal
from app.events.schemas import Envelope, SchemaError, parse
from app.models import DeadLetter, ProcessedEvent, utcnow

log = logging.getLogger("paystream.consumers")

# A handler may return a callable to run once its changes are committed.
Handler = Callable[[Session, Envelope], Callable[[], None] | None]


@dataclass(frozen=True)
class Consumer:
    name: str
    topics: tuple[str, ...]
    handle: Handler


REGISTRY: dict[str, Consumer] = {}


def consumer(name: str, *topics: str):
    def register(fn: Handler) -> Handler:
        REGISTRY[name] = Consumer(name, topics, fn)
        return fn

    return register


def subscribers(topic: str) -> list[Consumer]:
    _load_handlers()
    return [c for c in REGISTRY.values() if topic in c.topics]


def _load_handlers() -> None:
    import app.events.handlers  # noqa: F401  (registers the consumers)


def dispatch(topic: str, payload: str | bytes) -> dict[str, str]:
    """Hands one event to every consumer of its topic. Returns {consumer: outcome}."""
    return {c.name: process(c, payload, topic) for c in subscribers(topic)}


def _already(db: Session, name: str, event_id: str) -> bool:
    found = db.scalar(
        select(ProcessedEvent.id).where(
            ProcessedEvent.consumer == name, ProcessedEvent.event_id == event_id
        )
    )
    return found is not None


def process(c: Consumer, payload: str | bytes, topic: str, dead_letter: bool = True) -> str:
    """Returns processed, duplicate or dead (or failed, when dead_letter is False)."""
    raw = payload.decode() if isinstance(payload, bytes) else payload
    try:
        envelope = parse(raw)
    except SchemaError as exc:
        if dead_letter:
            _dead_letter(c.name, topic, None, raw, f"schema: {exc}")
        return "dead" if dead_letter else "failed"

    token = set_correlation_id(envelope.correlation_id)
    try:
        error: Exception | None = None
        for attempt in range(1, settings.consumer_max_attempts + 1):
            after = None
            with SessionLocal() as db:
                try:
                    if _already(db, c.name, envelope.event_id):
                        db.commit()
                        return "duplicate"
                    after = c.handle(db, envelope)
                    db.add(ProcessedEvent(consumer=c.name, event_id=envelope.event_id))
                    db.commit()
                except IntegrityError as exc:
                    db.rollback()
                    if _already(db, c.name, envelope.event_id):  # a concurrent delivery won
                        db.commit()
                        return "duplicate"
                    error = exc
                except Exception as exc:
                    db.rollback()
                    error = exc
                else:
                    if after is not None:
                        try:
                            after()
                        except Exception:
                            log.exception("after-commit step of %s failed", c.name)
                    return "processed"
            log.warning(
                "consumer %s failed on %s (attempt %d): %s",
                c.name,
                envelope.event_id,
                attempt,
                type(error).__name__,
            )
            if attempt < settings.consumer_max_attempts:
                time.sleep(settings.consumer_retry_backoff_seconds * 2 ** (attempt - 1))
        if dead_letter:
            _dead_letter(c.name, topic, envelope.event_id, raw, f"{type(error).__name__}: {error}")
            return "dead"
        return "failed"
    finally:
        reset_correlation_id(token)


def _dead_letter(name: str, topic: str, event_id: str | None, raw: str, error: str) -> None:
    from app.events.bus import get_bus

    with SessionLocal() as db:
        db.add(
            DeadLetter(
                consumer=name,
                topic=topic,
                event_id=event_id,
                payload=raw,
                error=error[:500],
                attempts=settings.consumer_max_attempts,
            )
        )
        db.commit()
    get_bus().dead_letter(topic, raw, error)
    log.error("event %s for %s moved to the dead-letter queue", event_id, name)


def retry_dead_letter(db: Session, letter: DeadLetter) -> str:
    """Runs a dead-lettered event through its consumer again."""
    _load_handlers()
    c = REGISTRY.get(letter.consumer)
    letter.attempts += 1
    letter.last_retry_at = utcnow()
    db.commit()
    if c is None:
        return "failed"
    outcome = process(c, letter.payload, letter.topic, dead_letter=False)
    if outcome in ("processed", "duplicate"):
        letter.resolved_at = utcnow()
        db.commit()
    return outcome
