from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from app.db import SessionLocal
from app.schemas import TransferRequest
from app.services import transfers
from tests.conftest import balance, instant_bank, send


def test_simultaneous_transfers_never_overdraw(accounts):
    alice, bob = accounts  # alice holds 10_000
    req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_cents=3_000)

    def go(i):
        with SessionLocal() as db:
            try:
                return transfers.submit(db, f"race-{i}", req, instant_bank)[0].status
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(go, range(10)))

    assert results.count("COMPLETED") == 3
    assert results.count(422) == 7
    assert balance(alice) == 1_000
    assert balance(bob) == 9_000


def test_unknown_account_is_404(client, accounts):
    alice, _ = accounts
    assert send(client, alice, 999_999, 1, "x").status_code == 404
