"""Refunds: the recipient of a completed payment gives it back to the payer.

Two steps, each its own commit. First the refund amount is held in the recipient's
wallet (COMPLETED -> REFUND_PENDING), so it can't be spent meanwhile. Then it is paid to
the payer (REFUND_PENDING -> REFUNDED). The original payment's entries are never touched:
the refund is a compensating journal that points at them. If the process dies between
the steps, the reconciler finishes the refund.
"""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db import with_retries
from app.models import Status, Transaction, TxnKind
from app.services import ledger, lifecycle


def _lock(db: Session, txn_id: int) -> Transaction | None:
    return db.get(Transaction, txn_id, with_for_update=True, populate_existing=True)


def request(db: Session, txn_id: int, wallet_id: int, user_id: int) -> Transaction:
    actor = f"user:{user_id}"

    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn is None or wallet_id not in (txn.from_account_id, txn.to_account_id):
            db.rollback()
            raise HTTPException(404, "Transaction not found.")
        if txn.to_account_id != wallet_id:
            db.rollback()
            raise HTTPException(403, "Only the person who received a payment can refund it.")
        if txn.kind != TxnKind.TRANSFER:
            db.rollback()
            raise HTTPException(409, "Demo funds can't be refunded.")
        if txn.status in (Status.REFUND_PENDING, Status.REFUNDED):
            db.rollback()
            raise HTTPException(409, "This payment has already been refunded.")
        if txn.status != Status.COMPLETED:
            db.rollback()
            raise HTTPException(409, "Only completed payments can be refunded.")
        lifecycle.transition(
            db, txn, Status.REFUND_PENDING, reason="refund requested by the recipient", actor=actor
        )
        try:
            ledger.hold_refund(db, txn)
        except ledger.NegativeBalance as exc:
            db.rollback()
            raise HTTPException(422, "Your balance is too low to refund this payment.") from exc
        db.commit()
        return txn

    with_retries(db, run)
    return finish(db, txn_id, actor)


def finish(db: Session, txn_id: int, actor: str = "system") -> Transaction:
    """Pays out a held refund. Does nothing if it was already paid."""

    def run() -> Transaction:
        txn = _lock(db, txn_id)
        if txn.status != Status.REFUND_PENDING:
            db.commit()
            return txn
        ledger.refund(db, txn)
        lifecycle.transition(
            db, txn, Status.REFUNDED, reason="refund paid to the payer", actor=actor
        )
        db.commit()
        return txn

    return with_retries(db, run)
