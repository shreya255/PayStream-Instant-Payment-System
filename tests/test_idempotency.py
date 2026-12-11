from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Transaction
from app.schemas import TransferRequest
from app.services import transfers
from tests.conftest import balance, instant_bank, send


def test_retry_with_same_key_returns_original_without_double_charge(client, accounts):
    alice, bob = accounts

    first = send(client, alice, bob, 2_500, "k1")
    second = send(client, alice, bob, 2_500, "k1")

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.headers["Idempotent-Replayed"] == "true"
    assert second.json() == first.json()
    assert first.json()["status"] == "COMPLETED"
    assert balance(alice) == 7_500
    assert balance(bob) == 2_500


def test_same_key_different_payload_is_rejected(client, accounts):
    alice, bob = accounts
    send(client, alice, bob, 100, "k2")

    assert send(client, alice, bob, 999, "k2").status_code == 409
    assert balance(alice) == 9_900


def test_missing_key_is_rejected(client, accounts):
    alice, bob = accounts
    body = {"from_account_id": alice, "to_account_id": bob, "amount_cents": 100}
    assert client.post("/transfers", json=body).status_code == 422


def test_concurrent_duplicates_charge_once(accounts):
    alice, bob = accounts
    req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_cents=1_000)

    def go(_):
        with SessionLocal() as db:
            return transfers.submit(db, "same-key", req, instant_bank)[0].id

    with ThreadPoolExecutor(8) as pool:
        ids = set(pool.map(go, range(8)))

    assert len(ids) == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Transaction)) == 1
    assert balance(alice) == 9_000
    assert balance(bob) == 1_000
