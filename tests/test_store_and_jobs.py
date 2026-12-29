"""Redis (through fakeredis): rate limits, tickets, locks, caches and fallback. Then the
background jobs, in process and under Celery."""

import time
from datetime import timedelta

import fakeredis
import pytest
import redis
from sqlalchemy import select, update

from app import jobs
from app.config import RATE_LIMITS
from app.db import SessionLocal
from app.events.bus import KafkaBus, set_bus
from app.infra.store import store
from app.models import OutboxEvent, ProcessedEvent, Status, Transaction, utcnow
from app.schemas import TransferRequest
from app.services import transfers
from app.services.settlement import BankStatus
from tests.conftest import PASSWORD, balance, pay


@pytest.fixture
def fake_redis():
    client = fakeredis.FakeRedis(decode_responses=True)
    store.use_redis(client)
    yield client
    store.use_redis(None)


class BrokenRedis:
    """A Redis that has gone away: every command fails."""

    def __getattr__(self, _name):
        def fail(*_args, **_kwargs):
            raise redis.ConnectionError("connection refused")

        return fail


# --- rate limits ----------------------------------------------------------------------


def test_logins_are_rate_limited_per_address_and_email(anon, fake_redis):
    limit, window = RATE_LIMITS["login"]
    wrong = {"email": "nobody@test.example.com", "password": "not-the-password"}
    codes = [anon.post("/api/v1/auth/login", json=wrong).status_code for _ in range(limit)]
    assert set(codes) == {401}

    blocked = anon.post("/api/v1/auth/login", json=wrong)
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= window
    assert blocked.json()["error"]["code"] == "rate_limited"

    # Someone else signing in from the same address is not blocked.
    ok = {"email": "alice@test.example.com", "password": PASSWORD}
    assert anon.post("/api/v1/auth/login", json=ok).status_code == 200

    keys = fake_redis.keys("paystream:rl:*")
    assert keys and not any("@" in k for k in keys)  # emails are hashed, never stored
    assert all(0 < fake_redis.ttl(k) <= window for k in keys)


def test_payments_are_rate_limited_per_user(client, accounts, fake_redis, monkeypatch):
    monkeypatch.setitem(RATE_LIMITS, "payment", (2, 60))
    assert pay(client, "bob", 100, "r1").status_code == 201
    assert pay(client, "bob", 100, "r2").status_code == 201
    assert pay(client, "bob", 100, "r3").status_code == 429
    assert balance(accounts[1]) == 200


def test_rate_limits_keep_working_when_redis_goes_away(anon):
    store.use_redis(BrokenRedis())
    limit, _ = RATE_LIMITS["login"]
    wrong = {"email": "nobody@test.example.com", "password": "not-the-password"}
    codes = [anon.post("/api/v1/auth/login", json=wrong).status_code for _ in range(limit + 1)]
    assert codes[-1] == 429  # counted in process instead
    assert store.ping() == "down"
    assert anon.get("/health/ready").status_code == 503
    store.use_redis(None)
    assert anon.get("/health/ready").status_code == 200


# --- tickets, locks, sessions, caches --------------------------------------------------


@pytest.mark.parametrize("use_fake", [False, True])
def test_tickets_work_once_and_locks_exclude(use_fake):
    if use_fake:
        store.use_redis(fakeredis.FakeRedis(decode_responses=True))
    ticket = store.issue_ticket("ws", "42", ttl=30)
    assert store.redeem_ticket("ws", ticket) == "42"
    assert store.redeem_ticket("ws", ticket) is None
    assert store.redeem_ticket("ws", "made-up") is None

    with store.lock("job:x", ttl=30) as first:
        with store.lock("job:x", ttl=30) as second:
            assert (first, second) == (True, False)
    with store.lock("job:x", ttl=30) as again:
        assert again  # released
    store.use_redis(None)


def test_signing_out_ends_the_access_token_too(anon, fake_redis):
    login = anon.post(
        "/api/v1/auth/login", json={"email": "alice@test.example.com", "password": PASSWORD}
    )
    token = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert anon.get("/api/v1/me", headers=token).status_code == 200
    out = anon.post("/api/v1/auth/logout", headers={"X-Requested-With": "paystream-web"})
    assert out.status_code == 204
    assert anon.get("/api/v1/me", headers=token).status_code == 401
    assert fake_redis.keys("paystream:revoked:sid:*")


def test_the_dashboard_cache_never_serves_stale_money(client, accounts, fake_redis):
    first = client.get("/api/v1/wallet/summary").json()
    assert first["balance_cents"] == 10_000
    assert fake_redis.keys("paystream:cache:summary:*")
    pay(client, "bob", 2_500, "c1")
    assert client.get("/api/v1/wallet/summary").json()["balance_cents"] == 7_500


def test_payments_never_trust_cached_balances(client, accounts, fake_redis):
    """Redis is a cache. Even a wrong cached balance can't let a payment overspend."""
    client.get("/api/v1/wallet/summary")
    for key in fake_redis.keys("paystream:cache:summary:*"):
        fake_redis.set(key, fake_redis.get(key).replace("10000", "99999999"))
    assert client.get("/api/v1/wallet/summary").json()["balance_cents"] == 99_999_999
    assert pay(client, "bob", 50_000, "c2").status_code == 422
    assert balance(accounts[0]) == 10_000


# --- background jobs ---------------------------------------------------------------------


class SettledBank:
    def send(self, *_):
        raise TimeoutError

    def status(self, _txn_id):
        return BankStatus.SETTLED


class UnreachableBank:
    def send(self, *_):
        raise TimeoutError

    def status(self, _txn_id):
        raise ConnectionError


def test_the_reconcile_job_finishes_due_payments(accounts, monkeypatch):
    alice, bob = accounts
    with SessionLocal() as db:
        req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_cents=800)
        txn, _ = transfers.submit(db, "job-1", req, UnreachableBank())
    assert txn.status == Status.UNKNOWN
    with SessionLocal() as db:
        db.execute(update(Transaction).values(next_reconcile_at=utcnow() - timedelta(seconds=1)))
        db.commit()

    monkeypatch.setattr(jobs, "get_bank", lambda: SettledBank())
    assert jobs.run_job("reconcile_due") == {"COMPLETED": 1}
    assert balance(bob) == 800
    assert jobs.status()["reconcile_due"]["last"]["outcome"] == "ok"


def test_a_job_runs_on_one_worker_at_a_time(accounts):
    with store.lock("job:maintenance", ttl=30):
        assert jobs.run_job("maintenance") == {"skipped": "already running elsewhere"}
    assert "processed_events_removed" in jobs.run_job("maintenance")


def test_maintenance_removes_only_what_has_expired(accounts):
    with SessionLocal() as db:
        db.add_all(
            [
                ProcessedEvent(
                    consumer="c", event_id="old", processed_at=utcnow() - timedelta(days=30)
                ),
                ProcessedEvent(consumer="c", event_id="new"),
            ]
        )
        db.commit()
    assert jobs.maintenance()["processed_events_removed"] == 1
    with SessionLocal() as db:
        assert db.scalars(select(ProcessedEvent.event_id)).all() == ["new"]


def test_celery_retries_a_failing_job_then_succeeds(accounts, monkeypatch):
    from app import worker

    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("database restarting")
        return {"done": len(calls)}

    monkeypatch.setitem(jobs.JOBS, "maintenance", (flaky, lambda: 3600))
    result = worker.maintenance.apply()
    assert result.get() == {"done": 3}
    assert len(calls) == 3
    assert jobs.status()["maintenance"]["failures_today"] == 2


def test_the_in_process_publisher_sends_events_soon_after_a_payment(client, accounts):
    scheduler = jobs.Scheduler()
    scheduler.start()
    try:
        pay(client, "bob", 100, "live")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with SessionLocal() as db:
                waiting = db.scalars(
                    select(OutboxEvent).where(OutboxEvent.published_at.is_(None))
                ).all()
            if not waiting:
                break
            time.sleep(0.05)
        assert not waiting
    finally:
        scheduler.shutdown()


def test_health_reports_the_outbox_and_survives_a_kafka_outage(anon, accounts, client):
    set_bus(KafkaBus("127.0.0.1:9", flush_seconds=1))
    pay(client, "bob", 100, "h1")
    ready = anon.get("/health/ready")
    assert ready.status_code == 200  # Kafka is not needed to take payments
    assert ready.json()["checks"]["outbox"]["waiting"] == 2
    assert anon.get("/health/live").json() == {"status": "ok"}
