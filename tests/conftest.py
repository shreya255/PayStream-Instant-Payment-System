import os

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import SessionLocal, make_engine
from app.events.bus import InMemoryBus, set_bus
from app.infra.store import store
from app.main import app
from app.models import Account, Base, Role, User
from app.services.auth import create_access_token, hash_secret
from app.services.settlement import BankStatus, get_bank

PASSWORD = "correct-horse-battery"
PIN = "4321"
# Hashed once: argon2 is deliberately slow.
_PASSWORD_HASH = hash_secret(PASSWORD)
_PIN_HASH = hash_secret(PIN)


class InstantBank:
    def send(self, _txn_id: int, _amount_cents: int) -> None:
        pass

    def status(self, _txn_id: int) -> BankStatus:
        return BankStatus.SETTLED


instant_bank = InstantBank()


def _user(db, name: str, cents: int, role: Role = Role.USER) -> Account:
    user = User(
        email=f"{name}@test.example.com",
        full_name=name,
        password_hash=_PASSWORD_HASH,
        pin_hash=_PIN_HASH,
        role=role,
    )
    db.add(user)
    db.flush()
    account = Account(owner=name, balance_cents=cents, user_id=user.id, handle=name)
    db.add(account)
    db.flush()
    return account


@pytest.fixture(autouse=True)
def accounts(tmp_path, monkeypatch):
    """Fresh schema per test. Set TEST_DATABASE_URL to run against Oracle; else SQLite.

    Creates alice (10_000 cents) and bob (0), each with a user who can sign in.
    """
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    SessionLocal.configure(bind=engine)
    monkeypatch.setattr(settings, "settlement_timeout_seconds", 0.1)
    monkeypatch.setattr(settings, "settlement_backoff_seconds", 0)
    monkeypatch.setattr(settings, "consumer_retry_backoff_seconds", 0)
    # The fraud check is off unless a test turns it on (tests/test_risk.py and others):
    # payment tests then don't depend on what the trained model makes of test data.
    monkeypatch.setattr(settings, "fraud_screening_enabled", False)
    # Fresh short-lived state per test: no Redis unless a test asks for it.
    store.use_redis(None)
    store.memory.clear()
    set_bus(InMemoryBus())

    with SessionLocal() as db:
        alice = _user(db, "alice", 10_000)
        bob = _user(db, "bob", 0)
        db.commit()
        ids = alice.id, bob.id
    yield ids
    engine.dispose()


def add_user(name: str, cents: int = 0, role: Role = Role.USER) -> int:
    with SessionLocal() as db:
        account = _user(db, name, cents, role)
        db.commit()
        return account.id


def headers_for(account_id: int) -> dict[str, str]:
    with SessionLocal() as db:
        user = db.get(User, db.get(Account, account_id).user_id)
        return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture
def anon():
    app.dependency_overrides[get_bank] = lambda: instant_bank
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client(anon, accounts):
    """Signed in as alice."""
    anon.headers.update(headers_for(accounts[0]))
    return anon


def send(client, src: int, dst: int, amount: int, key: str):
    body = {"from_account_id": src, "to_account_id": dst, "amount_cents": amount}
    return client.post(
        "/transfers", json=body, headers={"Idempotency-Key": key, "X-Transaction-Pin": PIN}
    )


def pay(client, to: str, amount: int, key: str, pin: str = PIN, **extra):
    body = {"to_handle": to, "amount_cents": amount, "pin": pin, **extra}
    return client.post("/api/v1/payments", json=body, headers={"Idempotency-Key": key})


def balance(account_id: int) -> int:
    with SessionLocal() as db:
        return db.get(Account, account_id).balance_cents
