import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, Status, Transaction

Bank = Callable[[int, int], None]  # (transaction_id, amount_cents) -> None, raises on failure

TRANSITIONS = {
    Status.PENDING: {Status.COMPLETED, Status.FAILED},
    Status.FAILED: {Status.REVERSED},
}

_bank_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="bank")


def simulated_bank(txn_id: int, amount_cents: int) -> None:
    """Downstream bank stand-in: some calls hang past the settlement timeout."""
    hang = random.random() < settings.bank_timeout_rate
    time.sleep(settings.settlement_timeout_seconds * 2 if hang else 0.05)


def get_bank() -> Bank:
    return simulated_bank


def transition(txn: Transaction, new: Status) -> None:
    if new not in TRANSITIONS.get(txn.status, set()):
        raise ValueError(f"illegal transition {txn.status} -> {new}")
    txn.status = new


def settle(db: Session, txn: Transaction, bank: Bank) -> Transaction:
    for attempt in range(1, settings.settlement_max_attempts + 1):
        # Saved before the call: after a crash, attempts > 0 means the bank may have the money.
        txn.attempts = attempt
        db.commit()
        try:
            _bank_pool.submit(bank, txn.id, txn.amount_cents).result(
                timeout=settings.settlement_timeout_seconds
            )
        except (TimeoutError, ConnectionError):
            if attempt < settings.settlement_max_attempts:
                time.sleep(settings.settlement_backoff_seconds * attempt)
            continue
        _credit(db, txn.to_account_id, txn.amount_cents)
        transition(txn, Status.COMPLETED)
        db.commit()
        return txn

    # shortcut: a timed-out call may still settle at the bank; a real integration
    # must query settlement status by txn id before reversing.
    transition(txn, Status.FAILED)
    db.commit()
    _credit(db, txn.from_account_id, txn.amount_cents)  # release the reserved funds
    transition(txn, Status.REVERSED)
    db.commit()
    return txn


def _credit(db: Session, account_id: int, cents: int) -> None:
    # One UPDATE takes the row lock itself; no SELECT ... FOR UPDATE round trip needed.
    db.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(balance_cents=Account.balance_cents + cents)
    )
