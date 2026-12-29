"""The payment state machine, the simulated bank's scenarios, reconciliation, manual
resolution, refunds and retries after deadlocks."""

import itertools
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import settings
from app.db import SessionLocal, with_retries
from app.main import app
from app.models import (
    Account,
    AuditLog,
    Journal,
    JournalKind,
    ReconciliationAttempt,
    Role,
    Status,
    Transaction,
    TransactionEvent,
    utcnow,
)
from app.schemas import TransferRequest
from app.services import ledger, lifecycle, settlement, transfers
from app.services.bank import SimulatedBank
from app.services.settlement import BankStatus, get_bank
from tests.conftest import PIN, add_user, balance, headers_for, instant_bank, pay

LATER = timedelta(hours=2)


class Clock:
    """The simulated bank's clock, moved by hand."""

    def __init__(self):
        self.now = utcnow()

    def __call__(self):
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FixedBank:
    """Every call answers the same way; None means the bank can't be reached."""

    def __init__(self, answer: BankStatus | None):
        self.answer = answer

    def send(self, _txn_id, _amount):
        raise TimeoutError

    def status(self, _txn_id):
        if self.answer is None:
            raise ConnectionError
        return self.answer


def _submit(src: int, dst: int, cents: int, key: str, bank) -> Transaction:
    with SessionLocal() as db:
        req = TransferRequest(from_account_id=src, to_account_id=dst, amount_cents=cents)
        return transfers.submit(db, key, req, bank)[0]


def _reconcile(txn_id: int, bank) -> Transaction:
    with SessionLocal() as db:
        return settlement.reconcile(db, txn_id, bank)


def _txn(txn_id: int) -> Transaction:
    with SessionLocal() as db:
        return db.get(Transaction, txn_id)


def _history(txn_id: int) -> list[str]:
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(TransactionEvent.to_status)
                .where(TransactionEvent.transaction_id == txn_id)
                .order_by(TransactionEvent.id)
            )
        )


def _balanced() -> bool:
    with SessionLocal() as db:
        report = ledger.verify(db)
        return report.balanced


def _held(account_id: int) -> int:
    with SessionLocal() as db:
        return db.get(Account, account_id).reserved_cents


# --- the state machine ----------------------------------------------------------


def test_only_listed_transitions_are_allowed():
    states = list(Status)
    for old, new in itertools.product(states, states):
        allowed = new in lifecycle.TRANSITIONS.get(old, set())
        assert lifecycle.can_transition(old, new) is allowed, (old, new)
        if not allowed:
            with pytest.raises(lifecycle.IllegalTransition):
                lifecycle.transition(None, Transaction(status=old), new)
    for final in lifecycle.FINAL:
        assert lifecycle.TRANSITIONS.get(final, set()) == set()


def test_a_rejected_request_leaves_nothing_behind(client, accounts):
    assert pay(client, "bob", 10_001, "too-much").status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Transaction)) == 0
        assert db.scalar(select(func.count()).select_from(TransactionEvent)) == 0
        assert db.scalar(select(func.count()).select_from(Journal)) == 1  # alice's opening
    # The same key can be used again once the problem is fixed.
    assert pay(client, "bob", 100, "too-much").status_code == 201


def test_the_timeline_shows_each_status_with_who_changed_it(client, accounts):
    txn_id = pay(client, "bob", 300, "tl").json()["id"]
    timeline = client.get(f"/api/v1/transactions/{txn_id}/timeline").json()
    assert [e["status"] for e in timeline] == [
        "INITIATED",
        "VALIDATING",
        "PENDING",
        "PROCESSING",
        "COMPLETED",
    ]
    assert timeline[0]["actor"] == "You"
    assert {e["actor"] for e in timeline[1:]} == {"PayStream"}
    # A stranger can't read it.
    carol = headers_for(add_user("carol"))
    assert client.get(f"/api/v1/transactions/{txn_id}/timeline", headers=carol).status_code == 404


# --- the simulated bank's scenarios ------------------------------------------------


def test_bank_never_received_it_so_the_hold_is_released(accounts):
    alice, bob = accounts
    txn = _submit(alice, bob, 1_061, "s61", SimulatedBank())
    assert txn.status == Status.REVERSED
    assert txn.attempts == settings.settlement_max_attempts  # resent, safely, by reference
    assert (balance(alice), _held(alice), balance(bob)) == (10_000, 0, 0)
    assert _history(txn.id)[-2:] == ["FAILED", "REVERSED"]
    assert _balanced()


def test_bank_booked_it_but_the_reply_was_lost_so_it_completes(accounts):
    alice, bob = accounts
    txn = _submit(alice, bob, 1_062, "s62", SimulatedBank())
    assert txn.status == Status.COMPLETED
    assert txn.attempts == 1  # the status check found it: no second send
    assert (balance(alice), balance(bob)) == (10_000 - 1_062, 1_062)
    assert _balanced()


def test_delayed_settlement_waits_then_completes(accounts):
    alice, bob = accounts
    clock = Clock()
    bank = SimulatedBank(clock)
    txn = _submit(alice, bob, 1_063, "s63", bank)
    assert txn.status == Status.UNKNOWN  # the bank has it but hasn't settled
    assert _held(alice) == 1_063 and balance(bob) == 0
    assert txn.next_reconcile_at is not None

    still = _reconcile(txn.id, bank)
    assert still.status == Status.UNKNOWN and still.reconcile_attempts == 1

    clock.advance(settings.bank_delay_seconds + 1)
    done = _reconcile(txn.id, bank)
    assert done.status == Status.COMPLETED
    assert (_held(alice), balance(bob)) == (0, 1_063)
    with SessionLocal() as db:
        checks = db.scalars(
            select(ReconciliationAttempt.bank_status).where(
                ReconciliationAttempt.transaction_id == txn.id
            )
        ).all()
    assert checks == ["PENDING", "SETTLED"]
    assert _balanced()


def test_bank_outage_holds_the_money_until_the_bank_answers(accounts):
    alice, bob = accounts
    clock = Clock()
    bank = SimulatedBank(clock)
    txn = _submit(alice, bob, 1_064, "s64", bank)
    assert txn.status == Status.UNKNOWN  # never treated as failed while unreachable
    assert (balance(alice), _held(alice)) == (10_000 - 1_064, 1_064)

    assert _reconcile(txn.id, bank).status == Status.UNKNOWN

    clock.advance(settings.bank_outage_seconds + 1)
    done = _reconcile(txn.id, bank)
    assert done.status == Status.REVERSED  # back up, and it says it never got it
    assert (balance(alice), _held(alice), balance(bob)) == (10_000, 0, 0)
    assert _balanced()


# --- reconciliation -------------------------------------------------------------


def test_checks_back_off_then_wait_for_an_administrator(accounts, monkeypatch):
    alice, bob = accounts
    monkeypatch.setattr(settings, "reconcile_max_attempts", 3)
    unreachable = FixedBank(None)
    txn = _submit(alice, bob, 500, "bo", unreachable)
    assert txn.status == Status.UNKNOWN

    gaps = []
    for _ in range(3):
        before = utcnow()
        checked = _reconcile(txn.id, unreachable)
        if checked.next_reconcile_at:
            gaps.append(round((checked.next_reconcile_at - before).total_seconds()))
    assert gaps == [30, 60]  # base, then doubled
    assert checked.needs_review and checked.next_reconcile_at is None
    with SessionLocal() as db:
        assert settlement.due_for_check(db, utcnow() + LATER) == []  # left for a person
        outcomes = db.scalars(
            select(ReconciliationAttempt.outcome).where(
                ReconciliationAttempt.transaction_id == txn.id
            )
        ).all()
    assert outcomes == ["STILL_HELD", "STILL_HELD", "NEEDS_REVIEW"]
    assert _held(alice) == 500  # still held, never guessed


def test_concurrent_reconcilers_settle_once(accounts):
    alice, bob = accounts
    txn = _submit(alice, bob, 900, "dup", FixedBank(None))
    settled = FixedBank(BankStatus.SETTLED)
    with ThreadPoolExecutor(5) as pool:
        statuses = list(pool.map(lambda _: _reconcile(txn.id, settled).status, range(5)))
    assert set(statuses) == {Status.COMPLETED}
    with SessionLocal() as db:
        kinds = db.scalars(select(Journal.kind).where(Journal.transaction_id == txn.id)).all()
    assert sorted(kinds) == [JournalKind.RESERVE, JournalKind.SETTLE]
    assert balance(bob) == 900
    assert _balanced()


def test_stuck_payments_are_recovered(accounts):
    alice, bob = accounts
    # One the request never sent (it died before the bank call)...
    with SessionLocal() as db:
        req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_cents=200)
        unsent, _ = transfers.reserve(db, "unsent", req)
    # ...and one it sent, then died before hearing back.
    sent = _submit(alice, bob, 300, "sent", FixedBank(None))
    with SessionLocal() as db:
        db.execute(
            update(Transaction)
            .where(Transaction.id == sent.id)
            .values(status=Status.PROCESSING, next_reconcile_at=None)
        )
        old = utcnow() - timedelta(seconds=settings.stuck_after_seconds + 5)
        db.execute(update(Transaction).values(updated_at=old))
        db.commit()
        assert settlement.due_for_check(db) == [unsent.id, sent.id]

    assert _reconcile(unsent.id, instant_bank).status == Status.CANCELLED
    assert _reconcile(sent.id, FixedBank(BankStatus.NOT_FOUND)).status == Status.REVERSED
    assert (balance(alice), _held(alice)) == (10_000, 0)
    assert _balanced()


# --- manual resolution ------------------------------------------------------------


def test_admin_resolution_defers_to_the_bank_and_is_audited(client, accounts):
    alice, bob = accounts
    admin = headers_for(add_user("root", role=Role.ADMIN))
    first = _submit(alice, bob, 400, "m1", FixedBank(None))
    second = _submit(alice, bob, 600, "m2", FixedBank(None))
    url = "/api/v1/admin/transactions/{}/resolve"
    body = {"outcome": "FAILED", "note": "Bank statement for the day shows no such payment"}

    # A user can't resolve anything; the refusal is recorded.
    assert client.post(url.format(first.id), json=body).status_code == 403

    # The bank answers: its answer wins over the administrator's.
    app.dependency_overrides[get_bank] = lambda: FixedBank(BankStatus.SETTLED)
    resp = client.post(url.format(first.id), json=body, headers=admin)
    assert resp.status_code == 200, resp.text
    assert resp.json()["decided_by"] == "bank"
    assert resp.json()["transaction"]["status"] == "COMPLETED"

    # The bank says it's still working on it: nobody may decide yet.
    app.dependency_overrides[get_bank] = lambda: FixedBank(BankStatus.PENDING)
    assert client.post(url.format(second.id), json=body, headers=admin).status_code == 409

    # The bank can't be reached: the administrator's decision applies.
    app.dependency_overrides[get_bank] = lambda: FixedBank(None)
    resp = client.post(url.format(second.id), json=body, headers=admin)
    assert resp.json()["decided_by"] == "admin"
    assert resp.json()["transaction"]["status"] == "REVERSED"
    assert client.post(url.format(second.id), json=body, headers=admin).status_code == 409
    app.dependency_overrides[get_bank] = lambda: instant_bank

    assert (balance(alice), balance(bob)) == (10_000 - 400, 400)
    detail = client.get(f"/api/v1/admin/transactions/{second.id}", headers=admin).json()
    assert detail["checks"][-1]["outcome"] == "MANUAL_REVERSED"
    assert [j["kind"] for j in detail["journals"]] == ["RESERVE", "RELEASE"]
    assert detail["timeline"][-1]["actor"].startswith("admin:")
    with SessionLocal() as db:
        actions = db.scalars(select(AuditLog.action).order_by(AuditLog.id)).all()
    assert "admin.access_denied" in actions
    assert actions.count("admin.resolve") == 2
    assert _balanced()


def test_ledger_check_endpoint_is_for_admins(client, accounts):
    admin = headers_for(add_user("root", role=Role.ADMIN))
    assert client.get("/api/v1/admin/ledger/verify").status_code == 403
    report = client.get("/api/v1/admin/ledger/verify", headers=admin).json()
    assert report["balanced"] is True
    assert report["total_debits_cents"] == report["total_credits_cents"]


# --- refunds ----------------------------------------------------------------------


def test_the_recipient_can_refund_a_payment_once(client, accounts):
    alice, bob = accounts
    txn_id = pay(client, "bob", 2_000, "r1").json()["id"]
    bob_h = headers_for(bob)
    url = f"/api/v1/transactions/{txn_id}/refund"

    assert client.get(f"/api/v1/transactions/{txn_id}", headers=bob_h).json()["can_refund"]
    assert client.post(url, json={"pin": PIN}).status_code == 403  # the payer can't
    carol = headers_for(add_user("carol"))
    assert client.post(url, json={"pin": PIN}, headers=carol).status_code == 404
    assert client.post(url, json={"pin": "0000"}, headers=bob_h).status_code == 403

    done = client.post(url, json={"pin": PIN}, headers=bob_h)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "REFUNDED"
    assert done.json()["can_refund"] is False
    assert client.post(url, json={"pin": PIN}, headers=bob_h).status_code == 409
    assert (balance(alice), balance(bob)) == (10_000, 0)
    assert _history(txn_id)[-2:] == ["REFUND_PENDING", "REFUNDED"]
    with SessionLocal() as db:
        refund = db.scalar(select(Journal).where(Journal.reference.like("%:REFUND")))
        settle = db.scalar(select(Journal).where(Journal.reference.like("%:SETTLE")))
        assert refund.reverses_journal_id == settle.id
    assert _balanced()


def test_a_refund_needs_the_money_to_still_be_there(client, accounts):
    alice, bob = accounts
    txn_id = pay(client, "bob", 2_000, "r2").json()["id"]
    bob_h = headers_for(bob)
    spent = client.post(
        "/api/v1/payments",
        json={"to_handle": "alice", "amount_cents": 1_500, "pin": PIN},
        headers={**bob_h, "Idempotency-Key": "spend"},
    )
    assert spent.status_code == 201
    resp = client.post(f"/api/v1/transactions/{txn_id}/refund", json={"pin": PIN}, headers=bob_h)
    assert resp.status_code == 422
    assert _txn(txn_id).status == Status.COMPLETED  # nothing changed
    assert _balanced()


# --- retries after deadlocks --------------------------------------------------------


def test_deadlock_victims_are_retried_and_other_errors_are_not(accounts):
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError("UPDATE accounts", {}, Exception("deadlock detected"))
        return "done"

    with SessionLocal() as db:
        assert with_retries(db, flaky) == "done"
        assert len(calls) == 2

        calls.clear()

        def duplicate():
            calls.append(1)
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))

        with pytest.raises(IntegrityError):
            with_retries(db, duplicate)
        assert len(calls) == 1


def test_history_filters_group_related_statuses(client, accounts):
    """The web app's filter shows Processing, Failed or returned, and Refunded; each
    covers the related statuses too."""
    alice, bob = accounts
    refunded = pay(client, "bob", 1_000, "f1").json()["id"]
    assert (
        client.post(
            f"/api/v1/transactions/{refunded}/refund", json={"pin": PIN}, headers=headers_for(bob)
        ).status_code
        == 200
    )
    completed = pay(client, "bob", 500, "f2").json()["id"]

    def ids(status: str) -> set[int]:
        page = client.get("/api/v1/transactions", params={"status": status}).json()
        return {t["id"] for t in page["items"]}

    assert refunded in ids("REFUNDED")
    assert completed not in ids("REFUNDED")
    assert completed in ids("COMPLETED")
    assert ids("FAILED") == set()
    assert client.get("/api/v1/transactions", params={"status": "BOGUS"}).status_code == 422
