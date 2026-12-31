"""Events: the transactional outbox, idempotent consumers, dead letters, and Kafka
(through librdkafka's built-in mock cluster, and with no broker at all)."""

import json
import threading
import time

import pytest
from sqlalchemy import func, select, update

from app.config import settings
from app.db import SessionLocal
from app.events import schemas
from app.events.bus import InMemoryBus, KafkaBus, set_bus
from app.events.consumers import REGISTRY, _load_handlers, dispatch
from app.events.publisher import backlog, drain, publish_outbox
from app.models import (
    DeadLetter,
    Notification,
    OutboxEvent,
    ProcessedEvent,
    Role,
    Status,
    Transaction,
)
from app.services import notifications as notifications_service
from tests.conftest import PIN, add_user, balance, headers_for, pay


def _outbox(topic: str | None = None) -> list[OutboxEvent]:
    with SessionLocal() as db:
        query = select(OutboxEvent).order_by(OutboxEvent.id)
        if topic:
            query = query.where(OutboxEvent.topic == topic)
        return list(db.scalars(query))


def _kinds(account_id: int) -> list[str]:
    with SessionLocal() as db:
        from app.models import Account

        user_id = db.get(Account, account_id).user_id
        return sorted(db.scalars(select(Notification.kind).where(Notification.user_id == user_id)))


def _count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_payment_events_are_written_with_the_payment_then_published(client, accounts):
    alice, bob = accounts
    resp = client.post(
        "/api/v1/payments",
        json={"to_handle": "bob", "amount_cents": 1_500, "pin": PIN},
        headers={"Idempotency-Key": "e1", "X-Request-ID": "trace-0001-abcd"},
    )
    assert resp.status_code == 201
    assert resp.headers["X-Request-ID"] == "trace-0001-abcd"

    rows = _outbox()
    assert [r.topic for r in rows] == ["payment.initiated", "payment.completed"]
    assert {r.correlation_id for r in rows} == {"trace-0001-abcd"}
    assert all(r.published_at is None for r in rows)  # nothing sent inside the payment
    payload = json.loads(rows[1].payload)
    assert payload["data"]["amount_cents"] == 1_500
    assert payload["key"] == str(resp.json()["id"])

    drain()
    assert _kinds(alice) == ["payment_sent"]
    assert _kinds(bob) == ["money_received"]
    with SessionLocal() as db:
        assert backlog(db)["waiting"] == 0


def test_the_same_event_delivered_twice_is_processed_once(client, accounts):
    alice, bob = accounts
    pay(client, "bob", 700, "e2")
    completed = _outbox("payment.completed")[0]

    first = dispatch(completed.topic, completed.payload)
    second = dispatch(completed.topic, completed.payload)
    assert first == {"notifier": "processed", "merchant-webhooks": "processed"}
    assert second == {"notifier": "duplicate", "merchant-webhooks": "duplicate"}
    assert (_kinds(alice), _kinds(bob)) == (["payment_sent"], ["money_received"])
    with SessionLocal() as db:
        marks = db.scalar(
            select(func.count())
            .select_from(ProcessedEvent)
            .where(ProcessedEvent.event_id == completed.event_id)
        )
    assert marks == 2  # one for each consumer


def test_a_failing_consumer_is_retried_then_dead_lettered_then_recovered(
    client, accounts, monkeypatch
):
    alice, bob = accounts
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("notification store unavailable")

    monkeypatch.setattr(notifications_service, "create", broken)
    pay(client, "bob", 900, "e3")
    drain()

    assert len(calls) == settings.consumer_max_attempts  # retried, then given up
    with SessionLocal() as db:
        letter = db.scalar(select(DeadLetter))
        assert letter.consumer == "notifier" and letter.topic == "payment.completed"
        assert "notification store unavailable" in letter.error
        txn = db.scalar(select(Transaction))
        assert txn.status == Status.COMPLETED  # the money moved regardless
    assert balance(bob) == 900

    monkeypatch.undo()
    admin = headers_for(add_user("root", role=Role.ADMIN))
    listed = client.get("/api/v1/admin/dead-letters", headers=admin).json()
    assert [d["id"] for d in listed] == [letter.id]
    retried = client.post(f"/api/v1/admin/dead-letters/{letter.id}/retry", headers=admin)
    assert retried.status_code == 200
    assert retried.json()["resolved_at"] is not None
    assert _kinds(bob) == ["money_received"]
    assert client.get("/api/v1/admin/dead-letters", headers=admin).json() == []


def test_events_must_match_their_schema(accounts):
    good = {
        "transaction_id": 1,
        "reference": "PS-00000001",
        "kind": "TRANSFER",
        "status": "COMPLETED",
        "previous_status": "PROCESSING",
        "amount_cents": 100,
        "currency": "USD",
        "from_account_id": 1,
        "to_account_id": 2,
    }
    assert (
        schemas.build(schemas.PAYMENT_COMPLETED, "1", good, None).typed_data().amount_cents == 100
    )
    for broken in ({**good, "amount_cents": 0}, {**good, "surprise": True}, {"transaction_id": 1}):
        with pytest.raises(schemas.SchemaError):
            schemas.build(schemas.PAYMENT_COMPLETED, "1", broken, None)
    with pytest.raises(schemas.SchemaError):
        schemas.build("payment.teleported", "1", good, None)

    for bad in ("not json", json.dumps({"topic": "payment.completed", "data": {}})):
        assert dispatch("payment.completed", bad) == {
            "notifier": "dead",
            "merchant-webhooks": "dead",
        }
    with SessionLocal() as db:
        errors = db.scalars(select(DeadLetter.error)).all()
    assert len(errors) == 4 and all(e.startswith("schema:") for e in errors)


# --- Kafka ---------------------------------------------------------------------------


def test_payments_complete_and_events_wait_when_kafka_is_down(client, accounts, monkeypatch):
    alice, bob = accounts
    set_bus(KafkaBus("127.0.0.1:9", flush_seconds=1))  # nothing listens there
    resp = pay(client, "bob", 1_100, "e4")
    assert resp.status_code == 201
    assert resp.json()["status"] == "COMPLETED"
    assert (balance(alice), balance(bob)) == (8_900, 1_100)

    assert publish_outbox() == {"published": 0, "failed": 2}
    rows = _outbox()
    assert all(r.published_at is None and r.attempts == 1 for r in rows)
    assert all(r.next_attempt_at is not None and r.last_error for r in rows)
    assert publish_outbox() == {"published": 0, "failed": 0}  # backing off, not hammering

    # Once events can flow again, nothing was lost.
    set_bus(InMemoryBus())
    with SessionLocal() as db:
        db.execute(update(OutboxEvent).values(next_attempt_at=None))
        db.commit()
    drain()
    assert _kinds(bob) == ["money_received"]
    assert all(r.published_at is not None for r in _outbox())


def test_events_that_keep_failing_are_parked(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "outbox_max_attempts", 1)
    set_bus(KafkaBus("127.0.0.1:9", flush_seconds=1))
    pay(client, "bob", 100, "e5")
    publish_outbox()
    with SessionLocal() as db:
        counts = backlog(db)
    assert counts["parked"] == 2 and counts["waiting"] == 0


@pytest.fixture
def kafka_mock():
    """A Kafka cluster inside librdkafka, for tests. Lives as long as its handle."""
    from confluent_kafka import Producer

    handle = Producer({"test.mock.num.brokers": 1, "bootstrap.servers": ""})
    brokers = handle.list_topics(timeout=5).brokers.values()
    yield ",".join(f"{b.host}:{b.port}" for b in brokers)
    handle.flush(1)


def test_events_round_trip_through_kafka_and_duplicates_are_ignored(client, accounts, kafka_mock):
    from app.events.kafka_worker import run_consumer

    alice, bob = accounts
    _load_handlers()
    # The mock cluster has no controller to create topics; it creates them on first use.
    set_bus(KafkaBus(kafka_mock, flush_seconds=10, create_topics=False))
    pay(client, "bob", 1_300, "e6")
    assert publish_outbox() == {"published": 2, "failed": 0}

    # One consumer, running as it would in the worker, reads the event and its replay.
    stop, result = threading.Event(), {}
    reader = threading.Thread(
        target=lambda: result.update(
            run_consumer(REGISTRY["notifier"], stop, kafka_mock, max_messages=2, idle_timeout=60)
        )
    )
    reader.start()
    deadline = time.monotonic() + 60
    while _kinds(bob) != ["money_received"] and time.monotonic() < deadline:
        time.sleep(0.2)
    assert _kinds(bob) == ["money_received"]

    # The publisher's acknowledgement got lost: the same event goes out again.
    with SessionLocal() as db:
        db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.topic == "payment.completed")
            .values(published_at=None)
        )
        db.commit()
    publish_outbox()  # (also sends the notification.requested events the first run made)
    assert _outbox("payment.completed")[0].published_at is not None
    reader.join(70)
    stop.set()
    assert result == {"processed": 1, "duplicate": 1}
    assert _kinds(bob) == ["money_received"]
    assert _kinds(alice) == ["payment_sent"]
