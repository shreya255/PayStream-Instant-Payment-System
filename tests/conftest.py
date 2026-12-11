import os

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import SessionLocal, make_engine
from app.main import app
from app.models import Account, Base
from app.services.settlement import get_bank


def instant_bank(_txn_id: int, _amount_cents: int) -> None:
    pass


@pytest.fixture(autouse=True)
def accounts(tmp_path, monkeypatch):
    """Fresh schema per test. Set TEST_DATABASE_URL to run against Oracle; else SQLite."""
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    SessionLocal.configure(bind=engine)
    monkeypatch.setattr(settings, "settlement_timeout_seconds", 0.1)
    monkeypatch.setattr(settings, "settlement_backoff_seconds", 0)

    with SessionLocal() as db:
        alice = Account(owner="alice", balance_cents=10_000)
        bob = Account(owner="bob", balance_cents=0)
        db.add_all([alice, bob])
        db.commit()
        ids = alice.id, bob.id
    yield ids
    engine.dispose()


@pytest.fixture
def client():
    app.dependency_overrides[get_bank] = lambda: instant_bank
    yield TestClient(app)
    app.dependency_overrides.clear()


def send(client, src: int, dst: int, amount: int, key: str):
    body = {"from_account_id": src, "to_account_id": dst, "amount_cents": amount}
    return client.post("/transfers", json=body, headers={"Idempotency-Key": key})


def balance(account_id: int) -> int:
    with SessionLocal() as db:
        return db.get(Account, account_id).balance_cents
