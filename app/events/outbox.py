"""The transactional outbox. enqueue() writes an event row in the caller's database
transaction, so the event exists exactly when the change it describes was committed.
A background job publishes the rows; see app.events.publisher."""

import threading

from sqlalchemy.orm import Session

from app.context import get_correlation_id
from app.events.schemas import build
from app.models import OutboxEvent

# Set after a commit that added events, so the publisher wakes up instead of waiting
# for its next tick.
wake = threading.Event()


def enqueue(db: Session, topic: str, key: str | int, data) -> OutboxEvent:
    envelope = build(topic, str(key), data, get_correlation_id())  # raises SchemaError
    row = OutboxEvent(
        event_id=envelope.event_id,
        topic=topic,
        key=envelope.key,
        payload=envelope.to_json(),
        correlation_id=envelope.correlation_id,
    )
    db.add(row)
    db.info["outbox_added"] = True
    return row
