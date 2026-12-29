"""The double-entry ledger: balanced, append-only, and in step with the wallets."""

import pytest
from sqlalchemy import select, text, update

from app.db import SessionLocal
from app.models import (
    Account,
    Journal,
    JournalKind,
    LedgerAccount,
    LedgerEntry,
    Status,
    Transaction,
    TransactionEvent,
)
from app.models.hooks import CASH_CODE, SETTLEMENT_CODE, ImmutableRecordError
from app.schemas import TransferRequest
from app.seed import seed
from app.services import ledger, transfers
from app.services.settlement import BankStatus
from tests.conftest import PIN, headers_for, instant_bank, pay


class RefusingBank:
    """Reachable, and says it never got the payment: the hold is released."""

    def send(self, _txn_id, _amount):
        raise TimeoutError

    def status(self, _txn_id):
        return BankStatus.NOT_FOUND


def _transfer(src: int, dst: int, cents: int, key: str, bank=instant_bank) -> Transaction:
    with SessionLocal() as db:
        req = TransferRequest(from_account_id=src, to_account_id=dst, amount_cents=cents)
        txn, _ = transfers.submit(db, key, req, bank)
        return txn


def _journals(txn_id: int) -> dict[str, Journal]:
    with SessionLocal() as db:
        rows = db.scalars(select(Journal).where(Journal.transaction_id == txn_id)).all()
        return {j.kind: j for j in rows}


def _report():
    with SessionLocal() as db:
        return ledger.verify(db)


def test_new_wallets_open_with_balanced_entries(accounts):
    report = _report()
    assert report.balanced, report
    # alice opened with 10_000 against the pooled cash account; bob with nothing.
    assert report.cash_cents == report.owed_to_wallets_cents == 10_000
    assert report.total_debits_cents == report.total_credits_cents == 10_000


def test_a_completed_payment_posts_reserve_then_settle(accounts):
    alice, bob = accounts
    txn = _transfer(alice, bob, 2_500, "k1")
    assert txn.status == Status.COMPLETED
    assert txn.reference == f"PS-{txn.id:08d}"

    journals = _journals(txn.id)
    assert set(journals) == {JournalKind.RESERVE, JournalKind.SETTLE}
    assert journals[JournalKind.RESERVE].reference == f"{txn.reference}:RESERVE"
    with SessionLocal() as db:
        for journal in journals.values():
            entries = db.scalars(
                select(LedgerEntry).where(LedgerEntry.journal_id == journal.id)
            ).all()
            debits = sum(e.amount_cents for e in entries if e.side == "D")
            credits = sum(e.amount_cents for e in entries if e.side == "C")
            assert debits == credits == 2_500 * (2 if journal.kind == JournalKind.SETTLE else 1)
        a, b = db.get(Account, alice), db.get(Account, bob)
        assert (a.balance_cents, a.reserved_cents) == (7_500, 0)
        assert (b.balance_cents, b.reserved_cents) == (2_500, 0)
        settlement = db.scalar(select(LedgerAccount).where(LedgerAccount.code == SETTLEMENT_CODE))
        assert settlement.balance_cents == 0  # in and out of the bank in one journal

    report = _report()
    assert report.balanced, report
    assert report.owed_to_wallets_cents == report.cash_cents == 10_000


def test_a_failed_payment_is_reversed_with_compensating_entries(accounts):
    alice, bob = accounts
    txn = _transfer(alice, bob, 4_000, "k2", bank=RefusingBank())
    assert txn.status == Status.REVERSED

    journals = _journals(txn.id)
    assert set(journals) == {JournalKind.RESERVE, JournalKind.RELEASE}
    release, reserve = journals[JournalKind.RELEASE], journals[JournalKind.RESERVE]
    assert release.reverses_journal_id == reserve.id  # the hold is undone, not deleted
    with SessionLocal() as db:
        a = db.get(Account, alice)
        assert (a.balance_cents, a.reserved_cents) == (10_000, 0)
        history = db.scalars(
            select(TransactionEvent.to_status)
            .where(TransactionEvent.transaction_id == txn.id)
            .order_by(TransactionEvent.id)
        ).all()
    assert history == ["INITIATED", "VALIDATING", "PENDING", "PROCESSING", "FAILED", "REVERSED"]
    assert _report().balanced


def test_a_journal_posts_once(accounts):
    alice, bob = accounts
    txn = _transfer(alice, bob, 1_000, "k3")
    with SessionLocal() as db:
        txn = db.get(Transaction, txn.id)
        with pytest.raises(ledger.DuplicatePosting):
            ledger.settle(db, txn)
        db.rollback()
        assert db.get(Account, bob).balance_cents == 1_000
    assert _report().balanced


def test_unbalanced_journals_are_refused(accounts):
    alice, _ = accounts
    with SessionLocal() as db:
        available = ledger.wallet_account(db, alice, "AVAILABLE")
        cash = db.scalar(select(LedgerAccount.id).where(LedgerAccount.code == CASH_CODE))
        with pytest.raises(ledger.UnbalancedJournal):
            ledger.post(
                db,
                reference="TEST:UNBALANCED",
                kind=JournalKind.OPENING,
                lines=[ledger.debit(cash, 100), ledger.credit(available, 99)],
            )
        db.rollback()
    assert _report().balanced


def test_balances_cannot_go_negative(accounts):
    alice, bob = accounts
    with SessionLocal() as db:
        bob_available = ledger.wallet_account(db, bob, "AVAILABLE")
        alice_available = ledger.wallet_account(db, alice, "AVAILABLE")
        with pytest.raises(ledger.NegativeBalance):
            ledger.post(
                db,
                reference="TEST:OVERDRAW",
                kind=JournalKind.OPENING,
                lines=[ledger.debit(bob_available, 1), ledger.credit(alice_available, 1)],
            )
        db.rollback()
        assert db.get(Account, bob).balance_cents == 0
    assert _report().balanced


def test_ledger_rows_cannot_be_changed_or_deleted(accounts):
    alice, bob = accounts
    _transfer(alice, bob, 500, "k4")
    with SessionLocal() as db:
        entry = db.scalars(select(LedgerEntry)).first()
        entry.amount_cents = 1
        with pytest.raises(ImmutableRecordError):
            db.flush()
        db.rollback()

        journal = db.scalars(select(Journal)).first()
        db.delete(journal)
        with pytest.raises(ImmutableRecordError):
            db.flush()
        db.rollback()

        event = db.scalars(select(TransactionEvent)).first()
        event.reason = "edited"
        with pytest.raises(ImmutableRecordError):
            db.flush()
        db.rollback()

        # The database refuses too, for anyone who skips the application.
        for sql in ("UPDATE ledger_entries SET amount_cents = 1", "DELETE FROM journals"):
            with pytest.raises(Exception, match="append-only"):
                db.execute(text(sql))
            db.rollback()
    assert _report().balanced


def test_verify_catches_a_wallet_edited_behind_the_ledgers_back(accounts):
    alice, _ = accounts
    with SessionLocal() as db:
        db.execute(update(Account).where(Account.id == alice).values(balance_cents=99_999))
        db.commit()
    report = _report()
    assert not report.balanced
    assert any("99999" in m for m in report.wallet_mismatches)


def test_every_api_flow_leaves_the_ledger_balanced(client, accounts):
    """Payments, a top-up, a refund and a failure, then one full check."""
    alice, bob = accounts
    with SessionLocal() as db:
        seed(db)  # the demo reserve that top-ups come from
    before = _report().owed_to_wallets_cents
    assert pay(client, "bob", 1_200, "p1").status_code == 201
    assert pay(client, "bob", 800, "p2").status_code == 201
    top = client.post(
        "/api/v1/wallet/top-up", json={"amount_cents": 5_000}, headers={"Idempotency-Key": "t1"}
    )
    assert top.status_code == 201, top.text
    _transfer(alice, bob, 300, "fail", bank=RefusingBank())

    with SessionLocal() as db:
        received = db.scalar(select(Transaction.id).where(Transaction.idempotency_key == "p1"))
    refund = client.post(
        f"/api/v1/transactions/{received}/refund", json={"pin": PIN}, headers=headers_for(bob)
    )
    assert refund.status_code == 200, refund.text
    assert refund.json()["status"] == "REFUNDED"

    report = _report()
    assert report.balanced, report
    assert report.owed_to_wallets_cents == before  # money moved around, never made
    with SessionLocal() as db:
        a, b = db.get(Account, alice), db.get(Account, bob)
        assert a.balance_cents == 10_000 - 1_200 - 800 + 5_000 + 1_200
        assert b.balance_cents == 800
