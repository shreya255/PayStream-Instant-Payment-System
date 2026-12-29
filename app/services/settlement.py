"""Moves held money through the (simulated) bank, and reconciles what the bank did.

The bank call carries the transaction id as its reference, and the bank processes each
reference once, so sending again after a timeout cannot pay twice.

A timeout does not mean the payment failed: the bank may have moved the money and only the
answer was lost. Before giving the payer's money back, settlement asks the bank for the
payment's status. Only when the bank says it never got the payment is the hold released.
If the bank cannot be reached, or has the payment but has not settled it, the payment
becomes UNKNOWN and the money stays held until reconciliation learns the answer.

Every outcome is applied under a lock on the transaction row, after re-reading its
status, and posts a uniquely referenced ledger journal, so two workers (or a worker and an
administrator) can never settle or refund the same payment twice.

Bank calls are made with no database transaction open, so a slow bank never holds a lock.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import with_retries
from app.models import ReconciliationAttempt, Status, Transaction, utcnow
from app.services import ledger, lifecycle
from app.services.bank import Bank, BankStatus, SimulatedBank, get_bank  # noqa: F401
from app.services.lifecycle import HOLDING

UNREACHABLE = "UNREACHABLE"
_bank_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="bank")


def _call(fn, *args):
    try:
        return _bank_pool.submit(fn, *args).result(timeout=settings.settlement_timeout_seconds)
    except FutureTimeout as exc:
        raise TimeoutError from exc


def bank_status(bank: Bank, txn_id: int) -> BankStatus | None:
    """The bank's answer, or None when the bank cannot be reached."""
    try:
        return BankStatus(_call(bank.status, txn_id))
    except (TimeoutError, ConnectionError):
        return None


def _lock(db: Session, txn_id: int) -> Transaction | None:
    return db.get(Transaction, txn_id, with_for_update=True, populate_existing=True)


def backoff(check_number: int) -> timedelta:
    """Wait before the next check: base, 2x base, 4x base ... capped."""
    seconds = settings.reconcile_backoff_base_seconds * 2 ** max(0, check_number - 1)
    return timedelta(seconds=min(seconds, settings.reconcile_backoff_max_seconds))


# --- the request path -----------------------------------------------------------


def settle(db: Session, txn: Transaction, bank: Bank) -> Transaction:
    txn = _lock(db, txn.id)
    if txn.status != Status.PENDING:  # cancelled or picked up elsewhere meanwhile
        db.commit()
        return txn
    lifecycle.transition(db, txn, Status.PROCESSING, reason="sent to the bank")
    for attempt in range(1, settings.settlement_max_attempts + 1):
        # Saved before the call: after a crash, attempts > 0 means the bank may have it.
        txn.attempts = attempt
        txn.updated_at = utcnow()
        db.commit()
        try:
            _call(bank.send, txn.id, txn.amount_cents)
        except (TimeoutError, ConnectionError) as exc:
            answer = bank_status(bank, txn.id)
            if answer in (BankStatus.SETTLED, BankStatus.PENDING):
                return _apply(db, txn.id, answer, "system", f"bank call {_what(exc)}")
            if attempt < settings.settlement_max_attempts:
                time.sleep(settings.settlement_backoff_seconds * attempt)
            continue
        return _apply(db, txn.id, BankStatus.SETTLED, "system", "bank confirmed")
    return _apply(db, txn.id, bank_status(bank, txn.id), "system", "retries used up")


def _what(exc: Exception) -> str:
    return "timed out" if isinstance(exc, TimeoutError) else "could not connect"


def complete_internal(db: Session, txn: Transaction) -> Transaction:
    """Settles a transfer that never leaves PayStream, such as demo funds."""

    def run() -> Transaction:
        locked = _lock(db, txn.id)
        if locked.status != Status.PENDING:
            db.commit()
            return locked
        lifecycle.transition(db, locked, Status.PROCESSING, reason="internal transfer")
        ledger.settle(db, locked)
        lifecycle.transition(db, locked, Status.COMPLETED, reason="credited")
        db.commit()
        return locked

    return with_retries(db, run)


def _apply(
    db: Session, txn_id: int, answer: BankStatus | None, actor: str, context: str
) -> Transaction:
    """Applies the bank's answer to a payment in flight. Returns the transaction."""

    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn.status not in (Status.PROCESSING, Status.UNKNOWN):
            db.commit()
            return txn
        _finish(db, txn, answer, actor, context)
        if txn.status == Status.UNKNOWN and txn.next_reconcile_at is None and not txn.needs_review:
            txn.next_reconcile_at = utcnow() + backoff(txn.reconcile_attempts + 1)
        db.commit()
        return txn

    return with_retries(db, run)


def _finish(
    db: Session, txn: Transaction, answer: BankStatus | None, actor: str, context: str
) -> None:
    """Moves a locked PROCESSING or UNKNOWN payment on, given what the bank said."""
    if answer == BankStatus.SETTLED:
        ledger.settle(db, txn)
        lifecycle.transition(
            db, txn, Status.COMPLETED, reason=f"bank settled the payment ({context})", actor=actor
        )
    elif answer == BankStatus.NOT_FOUND:
        # The bank confirms it never moved the money, so giving it back is safe. Failing
        # and releasing commit together: apart, a crash between them would strand the hold.
        lifecycle.transition(
            db, txn, Status.FAILED, reason=f"the bank has no record of it ({context})", actor=actor
        )
        ledger.release(db, txn)
        lifecycle.transition(
            db, txn, Status.REVERSED, reason="hold released to the payer", actor=actor
        )
    elif txn.status == Status.PROCESSING:
        why = (
            "bank accepted the payment; settlement pending"
            if answer == BankStatus.PENDING
            else f"bank did not answer ({context})"
        )
        lifecycle.transition(db, txn, Status.UNKNOWN, reason=why, actor=actor)


# --- reconciliation -----------------------------------------------------------


def due_for_check(db: Session, now: datetime | None = None, limit: int = 100) -> list[int]:
    """Payments the reconciler should look at now.

    UNKNOWN ones whose next check is due (unless waiting for an administrator), and
    PENDING, PROCESSING or REFUND_PENDING ones untouched for STUCK_AFTER_SECONDS, which
    means the request handling them died.
    """
    now = now or utcnow()
    stale = now - timedelta(seconds=settings.stuck_after_seconds)
    touched = func.coalesce(Transaction.updated_at, Transaction.created_at)
    query = select(Transaction.id).where(
        or_(
            and_(
                Transaction.status == Status.UNKNOWN,
                Transaction.needs_review.is_(False),
                or_(Transaction.next_reconcile_at.is_(None), Transaction.next_reconcile_at <= now),
            ),
            and_(
                Transaction.status.in_([Status.PENDING, Status.PROCESSING, Status.REFUND_PENDING]),
                touched < stale,
            ),
        )
    )
    return list(db.scalars(query.order_by(Transaction.id).limit(limit)))


def reconcile(db: Session, txn_id: int, bank: Bank, actor: str = "reconciler") -> Transaction:
    """Checks one payment and finishes it if the outcome is now known.

    Safe to run any number of times, from any number of workers.
    """
    txn = db.get(Transaction, txn_id, populate_existing=True)
    if txn is None:
        db.rollback()
        raise LookupError(txn_id)
    status, touched = txn.status, txn.updated_at or txn.created_at
    db.commit()  # no transaction stays open while the bank is called

    if status == Status.REFUND_PENDING:
        from app.services import refunds

        return refunds.finish(db, txn_id, actor)
    if status == Status.PENDING:
        # Never handed to the bank. Leave a young one to the request that owns it.
        if touched > utcnow() - timedelta(seconds=settings.stuck_after_seconds):
            return txn
        return _cancel_unsent(db, txn_id, actor)
    if status not in (Status.PROCESSING, Status.UNKNOWN):
        return txn
    return check_with_bank(db, txn_id, bank, actor)


def check_with_bank(
    db: Session, txn_id: int, bank: Bank, actor: str, note: str | None = None
) -> Transaction:
    answer = bank_status(bank, txn_id)  # outside any database transaction

    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn.status not in (Status.PROCESSING, Status.UNKNOWN):
            db.commit()
            return txn
        txn.reconcile_attempts += 1
        _finish(db, txn, answer, actor, "reconciliation check")
        next_at = None
        if txn.status == Status.UNKNOWN:
            if txn.reconcile_attempts >= settings.reconcile_max_attempts:
                txn.needs_review = True
                txn.next_reconcile_at = None
            else:
                next_at = utcnow() + backoff(txn.reconcile_attempts)
                txn.next_reconcile_at = next_at
        _record(db, txn, answer, actor, note, next_at)
        db.commit()
        return txn

    return with_retries(db, run)


def _record(
    db: Session,
    txn: Transaction,
    answer: BankStatus | None,
    actor: str,
    note: str | None,
    next_at: datetime | None,
    outcome: str | None = None,
) -> None:
    if outcome is None:
        if txn.status in (Status.COMPLETED, Status.REVERSED):
            outcome = str(txn.status)
        elif txn.needs_review:
            outcome = "NEEDS_REVIEW"
        else:
            outcome = "STILL_HELD"
    db.add(
        ReconciliationAttempt(
            transaction_id=txn.id,
            attempt=txn.reconcile_attempts,
            bank_status=answer or UNREACHABLE,
            outcome=outcome,
            actor=actor[:40],
            note=note and note[:200],
            next_attempt_at=next_at,
        )
    )


def _cancel_unsent(db: Session, txn_id: int, actor: str) -> Transaction:
    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn.status != Status.PENDING or txn.attempts:
            db.commit()
            return txn
        lifecycle.transition(
            db, txn, Status.CANCELLED, reason="never reached the bank; hold released", actor=actor
        )
        ledger.release(db, txn)
        db.commit()
        return txn

    return with_retries(db, run)


def resolve_manually(
    db: Session, txn_id: int, outcome: Status, note: str, admin_id: int, bank: Bank
) -> tuple[Transaction, str]:
    """An administrator's decision for a payment the bank cannot confirm.

    The bank is asked first, and its answer always wins: the decision only applies while
    the bank cannot be reached. Returns (transaction, who decided: "bank" or "admin").
    """
    actor = f"admin:{admin_id}"
    answer = bank_status(bank, txn_id)
    if answer in (BankStatus.SETTLED, BankStatus.NOT_FOUND):
        return check_with_bank(db, txn_id, bank, actor, note=f"bank answered: {note}"), "bank"
    if answer == BankStatus.PENDING:
        raise HTTPException(
            409, "The bank has this payment and will settle it. Check it again later."
        )

    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn is None:
            db.rollback()
            raise LookupError(txn_id)
        if txn.status not in (Status.PROCESSING, Status.UNKNOWN):
            db.rollback()
            raise HTTPException(409, f"This payment is already {txn.status.lower()}.")
        txn.reconcile_attempts += 1
        decided = BankStatus.SETTLED if outcome == Status.COMPLETED else BankStatus.NOT_FOUND
        _finish(db, txn, decided, actor, f"resolved by an administrator: {note}")
        _record(db, txn, None, actor, note, None, outcome=f"MANUAL_{txn.status}")
        db.commit()
        return txn

    return with_retries(db, run), "admin"


def held_summary(db: Session) -> dict[str, int]:
    """Counts for the reconciliation dashboard."""
    rows = db.execute(
        select(Transaction.status, Transaction.needs_review, func.count())
        .where(Transaction.status.in_([*HOLDING, Status.REFUND_PENDING]))
        .group_by(Transaction.status, Transaction.needs_review)
    ).all()
    out = {
        "pending": 0,
        "on_hold": 0,
        "processing": 0,
        "unknown": 0,
        "needs_review": 0,
        "refund_pending": 0,
    }
    for status, review, count in rows:
        if review:
            out["needs_review"] += count
        out[status.lower()] += count
    out["due_now"] = len(due_for_check(db, limit=1000))
    return out
