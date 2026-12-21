"""Moves reserved money through the (simulated) bank.

The bank call carries the transaction id as its reference, and the bank processes each
reference once, so sending again after a timeout cannot pay twice.

A timeout does not mean the payment failed: the bank may have moved the money and only the
answer was lost. Before giving the sender's money back, settlement asks the bank for the
transaction's status. If the bank says it never got the payment, the sender is refunded.
If the bank cannot be reached, the transaction becomes UNKNOWN and the money stays held
until reconcile() learns the answer.
"""

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import timedelta
from enum import StrEnum
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, Status, Transaction, utcnow


class BankStatus(StrEnum):
    SETTLED = "SETTLED"
    NOT_FOUND = "NOT_FOUND"


class Bank(Protocol):
    def send(self, txn_id: int, amount_cents: int) -> None:
        """Returns when the bank confirms. Raises TimeoutError or ConnectionError."""

    def status(self, txn_id: int) -> BankStatus:
        """What the bank did with this reference. Raises TimeoutError or ConnectionError."""


TRANSITIONS = {
    Status.PENDING: {Status.COMPLETED, Status.FAILED, Status.UNKNOWN},
    Status.UNKNOWN: {Status.COMPLETED, Status.FAILED},
    Status.FAILED: {Status.REVERSED},
}
# Settled states never change again.
FINAL = {Status.COMPLETED, Status.REVERSED}
HELD = {Status.PENDING, Status.UNKNOWN}

_bank_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="bank")


class SimulatedBank:
    """Downstream bank stand-in. Some calls hang past the settlement timeout.

    A hung call has still reached the bank half the time, as with a real network timeout.
    The bank's records live in memory, so they are lost when the server restarts.
    """

    def __init__(self) -> None:
        self._settled: set[int] = set()
        self._lock = threading.Lock()

    def _hangs(self) -> bool:
        return random.random() < settings.bank_timeout_rate

    def send(self, txn_id: int, amount_cents: int) -> None:
        hang = self._hangs()
        if not hang or random.random() < 0.5:
            with self._lock:
                self._settled.add(txn_id)  # a repeated reference is ignored
        time.sleep(settings.settlement_timeout_seconds * 2 if hang else 0.05)

    def status(self, txn_id: int) -> BankStatus:
        if self._hangs():
            time.sleep(settings.settlement_timeout_seconds * 2)
        with self._lock:
            return BankStatus.SETTLED if txn_id in self._settled else BankStatus.NOT_FOUND


_bank = SimulatedBank()


def get_bank() -> Bank:
    return _bank


def transition(txn: Transaction, new: Status) -> None:
    if new not in TRANSITIONS.get(txn.status, set()):
        raise ValueError(f"illegal transition {txn.status} -> {new}")
    txn.status = new


def _call(fn, *args):
    try:
        return _bank_pool.submit(fn, *args).result(timeout=settings.settlement_timeout_seconds)
    except FutureTimeout as exc:
        raise TimeoutError from exc


def _bank_status(bank: Bank, txn_id: int) -> BankStatus | None:
    """The bank's answer, or None when the bank cannot be reached."""
    try:
        return BankStatus(_call(bank.status, txn_id))
    except (TimeoutError, ConnectionError):
        return None


def settle(db: Session, txn: Transaction, bank: Bank) -> Transaction:
    for attempt in range(1, settings.settlement_max_attempts + 1):
        # Saved before the call: after a crash, attempts > 0 means the bank may have the money.
        txn.attempts = attempt
        db.commit()
        try:
            _call(bank.send, txn.id, txn.amount_cents)
        except (TimeoutError, ConnectionError):
            if _bank_status(bank, txn.id) == BankStatus.SETTLED:
                return _complete(db, txn)
            if attempt < settings.settlement_max_attempts:
                time.sleep(settings.settlement_backoff_seconds * attempt)
            continue
        return _complete(db, txn)

    return _resolve(db, txn, _bank_status(bank, txn.id))


def complete_internal(db: Session, txn: Transaction) -> Transaction:
    """Settles a transfer that never leaves PayStream, such as a demo top-up."""
    return _complete(db, txn)


def _complete(db: Session, txn: Transaction) -> Transaction:
    _credit(db, txn.to_account_id, txn.amount_cents)
    transition(txn, Status.COMPLETED)
    db.commit()
    return txn


def _resolve(db: Session, txn: Transaction, bank_status: BankStatus | None) -> Transaction:
    if bank_status == BankStatus.SETTLED:
        return _complete(db, txn)
    if bank_status == BankStatus.NOT_FOUND:
        # The bank confirms it never moved the money, so giving it back is safe. Failing and
        # refunding are saved in one commit: saved apart, a crash between them would leave
        # the money held under FAILED, which nothing checks again, and a concurrent
        # reconciliation could read the half-finished state.
        transition(txn, Status.FAILED)
        _credit(db, txn.from_account_id, txn.amount_cents)  # release the reserved funds
        transition(txn, Status.REVERSED)
        db.commit()
        return txn
    if txn.status != Status.UNKNOWN:
        transition(txn, Status.UNKNOWN)
        db.commit()
    return txn


def reconcile(db: Session, txn_id: int, bank: Bank) -> Transaction:
    """Asks the bank about one held transaction and finishes it if the bank knows.

    Locks the transaction row, so two reconciliations of the same payment cannot both
    credit or refund it.
    """
    bank_status = _bank_status(bank, txn_id)
    txn = db.get(Transaction, txn_id, with_for_update=True, populate_existing=True)
    if txn is None:
        raise LookupError(txn_id)
    if txn.status not in HELD:
        db.commit()  # someone else finished it first; release the lock
        return txn
    if txn.status == Status.PENDING:
        transition(txn, Status.UNKNOWN)
    return _resolve(db, txn, bank_status)


def stuck_transaction_ids(db: Session, older_than: timedelta = timedelta(minutes=2)) -> list[int]:
    """UNKNOWN payments, and PENDING ones left behind by a crash mid-settlement."""
    cutoff = utcnow() - older_than
    query = select(Transaction.id).where(
        (Transaction.status == Status.UNKNOWN)
        | ((Transaction.status == Status.PENDING) & (Transaction.created_at < cutoff))
    )
    return list(db.scalars(query.order_by(Transaction.id)))


def _credit(db: Session, account_id: int, cents: int) -> None:
    # One UPDATE takes the row lock itself; no SELECT ... FOR UPDATE round trip needed.
    db.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(balance_cents=Account.balance_cents + cents)
    )
