import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Status, Transaction, utcnow
from app.services import ledger, lifecycle, settlement
from app.services.settlement import BankStatus, get_bank
from tests.conftest import balance, send

LATER = timedelta(hours=1)  # past every scheduled check


class ScriptedBank:
    """send() hangs for the first `hangs` calls; status() answers `answer`.

    `answer` None means status checks hang too, so the bank cannot be reached.
    """

    def __init__(self, hangs: int = 0, answer: BankStatus | None = BankStatus.NOT_FOUND):
        self.hangs, self.answer = hangs, answer
        self.sends: list[int] = []
        self.status_calls = 0

    def send(self, txn_id, _amount):
        self.sends.append(txn_id)
        if len(self.sends) <= self.hangs:
            time.sleep(0.5)  # longer than the 0.1s test timeout

    def status(self, _txn_id):
        self.status_calls += 1
        if self.answer is None:
            time.sleep(0.5)
        return self.answer


def use(bank) -> None:
    app.dependency_overrides[get_bank] = lambda: bank


def test_bank_says_it_never_got_the_payment_so_sender_is_refunded(client, accounts):
    alice, bob = accounts
    use(ScriptedBank(hangs=99, answer=BankStatus.NOT_FOUND))

    resp = send(client, alice, bob, 4_000, "t1")

    assert resp.status_code == 201
    assert resp.json()["status"] == "REVERSED"
    assert resp.json()["attempts"] == settings.settlement_max_attempts
    assert balance(alice) == 10_000
    assert balance(bob) == 0


def test_unreachable_bank_holds_the_money_instead_of_refunding(client, accounts):
    alice, bob = accounts
    use(ScriptedBank(hangs=99, answer=None))

    resp = send(client, alice, bob, 4_000, "t-unknown")

    assert resp.json()["status"] == "UNKNOWN"
    assert balance(alice) == 6_000  # still reserved: the bank may have paid it
    assert balance(bob) == 0


@pytest.mark.parametrize(
    "answer,status,alice_after,bob_after",
    [
        (BankStatus.SETTLED, "COMPLETED", 6_000, 4_000),
        (BankStatus.NOT_FOUND, "REVERSED", 10_000, 0),
    ],
)
def test_reconcile_finishes_a_held_payment_once(
    client, accounts, answer, status, alice_after, bob_after
):
    alice, bob = accounts
    use(ScriptedBank(hangs=99, answer=None))
    txn_id = send(client, alice, bob, 4_000, "t-held").json()["id"]

    bank = ScriptedBank(answer=answer)

    def go(_):
        with SessionLocal() as db:
            return settlement.reconcile(db, txn_id, bank).status

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(go, range(4)))

    assert set(results) == {status}
    assert balance(alice) == alice_after  # credited or refunded exactly once
    assert balance(bob) == bob_after


def test_a_crash_during_the_refund_leaves_the_payment_for_the_next_check(
    client, accounts, monkeypatch
):
    alice, bob = accounts
    use(ScriptedBank(hangs=99, answer=None))
    txn_id = send(client, alice, bob, 4_000, "t-crash").json()["id"]

    def power_cut(*_args):
        raise RuntimeError("power cut")

    monkeypatch.setattr(ledger, "release", power_cut)
    with SessionLocal() as db, pytest.raises(RuntimeError):
        settlement.reconcile(db, txn_id, ScriptedBank(answer=BankStatus.NOT_FOUND))
    monkeypatch.undo()

    # Nothing half-done was saved: the payment is still held and still checked.
    with SessionLocal() as db:
        assert db.get(Transaction, txn_id).status == Status.UNKNOWN
        assert settlement.due_for_check(db, utcnow() + LATER) == [txn_id]
        done = settlement.reconcile(db, txn_id, ScriptedBank(answer=BankStatus.NOT_FOUND))
        assert done.status == Status.REVERSED
    assert balance(alice) == 10_000


def test_reconcile_leaves_it_held_while_the_bank_is_unreachable(client, accounts):
    alice, bob = accounts
    use(ScriptedBank(hangs=99, answer=None))
    txn_id = send(client, alice, bob, 4_000, "t-still").json()["id"]

    with SessionLocal() as db:
        assert settlement.reconcile(db, txn_id, ScriptedBank(answer=None)).status == "UNKNOWN"
        assert settlement.due_for_check(db) == []  # the next check waits for its backoff
        assert settlement.due_for_check(db, utcnow() + LATER) == [txn_id]
    assert balance(alice) == 6_000


def test_timed_out_call_that_reached_the_bank_completes_without_resending(client, accounts):
    alice, bob = accounts
    bank = ScriptedBank(hangs=1, answer=BankStatus.SETTLED)
    use(bank)

    resp = send(client, alice, bob, 4_000, "t-landed")

    assert resp.json()["status"] == "COMPLETED"
    assert resp.json()["attempts"] == 1
    assert len(bank.sends) == 1
    assert balance(bob) == 4_000


def test_timeout_then_success_completes(client, accounts):
    alice, bob = accounts
    use(ScriptedBank(hangs=1, answer=BankStatus.NOT_FOUND))

    resp = send(client, alice, bob, 4_000, "t2")

    assert resp.json()["status"] == "COMPLETED"
    assert resp.json()["attempts"] == 2
    assert balance(alice) == 6_000
    assert balance(bob) == 4_000


def test_attempt_is_saved_before_bank_call(client, accounts):
    # What a crash during the bank call would leave behind: the attempt must already be recorded.
    alice, bob = accounts
    seen = []

    class PeekingBank(ScriptedBank):
        def send(self, txn_id, _amount):
            with SessionLocal() as db:
                seen.append(db.get(Transaction, txn_id).attempts)

    use(PeekingBank())

    assert send(client, alice, bob, 1_000, "t3").json()["status"] == "COMPLETED"
    assert seen == [1]


@pytest.mark.parametrize(
    "start,new",
    [
        (Status.COMPLETED, Status.REVERSED),
        (Status.PENDING, Status.REVERSED),
        (Status.REVERSED, Status.PENDING),
        (Status.UNKNOWN, Status.REVERSED),
        (Status.COMPLETED, Status.UNKNOWN),
    ],
)
def test_illegal_transitions_rejected(start, new):
    assert not lifecycle.can_transition(start, new)
    with pytest.raises(lifecycle.IllegalTransition):
        lifecycle.transition(None, Transaction(status=start), new)
