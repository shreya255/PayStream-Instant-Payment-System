import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from app.config import settings
from app.db import SessionLocal
from app.models import Account
from app.schemas import TransferRequest
from app.services import transfers
from tests.conftest import balance, instant_bank, pay, send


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


def test_reads_dont_wait_for_a_writer(client, accounts):
    """On SQLite a payment being written must not hold up someone looking at their wallet."""
    with SessionLocal() as writer:
        account = writer.get(Account, accounts[1], with_for_update=True)
        account.owner = "changing"
        writer.flush()
        started = time.perf_counter()
        assert client.get("/api/v1/wallet").status_code == 200
        assert client.get("/api/v1/transactions").status_code == 200
        assert time.perf_counter() - started < 2
        writer.rollback()


def test_parallel_wrong_pins_all_count(client, accounts):
    """Guessing at the same moment gives no more tries than guessing one by one."""

    def guess(i):
        return pay(client, "bob", 100, f"guess-{i}", pin="0000").status_code

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(guess, range(8)))
    assert results.count(403) == settings.pin_max_attempts - 1
    assert set(results) == {403, 429}
    assert pay(client, "bob", 100, "right-but-late").status_code == 429
    assert balance(accounts[1]) == 0
