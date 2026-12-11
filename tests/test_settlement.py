import time

import pytest

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Status, Transaction
from app.services.settlement import get_bank, transition
from tests.conftest import balance, send


def hanging_bank(_txn_id, _amount):
    time.sleep(0.5)  # longer than the 0.1s test timeout


def test_bank_timeouts_exhaust_retries_and_reverse(client, accounts):
    alice, bob = accounts
    app.dependency_overrides[get_bank] = lambda: hanging_bank

    resp = send(client, alice, bob, 4_000, "t1")

    assert resp.status_code == 201
    assert resp.json()["status"] == "REVERSED"
    assert resp.json()["attempts"] == settings.settlement_max_attempts
    assert balance(alice) == 10_000
    assert balance(bob) == 0


def test_timeout_then_success_completes(client, accounts):
    alice, bob = accounts
    calls = []

    def flaky_bank(txn_id, amount):
        calls.append(txn_id)
        if len(calls) == 1:
            hanging_bank(txn_id, amount)

    app.dependency_overrides[get_bank] = lambda: flaky_bank

    resp = send(client, alice, bob, 4_000, "t2")

    assert resp.json()["status"] == "COMPLETED"
    assert resp.json()["attempts"] == 2
    assert balance(alice) == 6_000
    assert balance(bob) == 4_000


def test_attempt_is_saved_before_bank_call(client, accounts):
    # What a crash during the bank call would leave behind: the attempt must already be recorded.
    alice, bob = accounts
    seen = []

    def peeking_bank(txn_id, _amount):
        with SessionLocal() as db:
            seen.append(db.get(Transaction, txn_id).attempts)

    app.dependency_overrides[get_bank] = lambda: peeking_bank

    assert send(client, alice, bob, 1_000, "t3").json()["status"] == "COMPLETED"
    assert seen == [1]


@pytest.mark.parametrize(
    "start,new",
    [
        (Status.COMPLETED, Status.REVERSED),
        (Status.PENDING, Status.REVERSED),
        (Status.REVERSED, Status.PENDING),
    ],
)
def test_illegal_transitions_rejected(start, new):
    with pytest.raises(ValueError):
        transition(Transaction(status=start), new)
