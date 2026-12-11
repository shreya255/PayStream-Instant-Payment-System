from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Account, Transaction
from app.schemas import TransferRequest
from app.services.settlement import Bank, settle


def submit(db: Session, key: str, req: TransferRequest, bank: Bank) -> tuple[Transaction, bool]:
    """Returns (txn, replayed). A replay returns the stored txn and touches nothing."""
    txn, replayed = reserve(db, key, req)
    return (txn, True) if replayed else (settle(db, txn, bank), False)


def reserve(db: Session, key: str, req: TransferRequest) -> tuple[Transaction, bool]:
    """Debit the sender and record a PENDING transaction. Returns (txn, replayed)."""
    existing = _find(db, key)
    if existing:
        return _same_request(existing, req), True

    # SELECT ... FOR UPDATE: the sender row stays locked until commit/rollback
    sender = db.get(Account, req.from_account_id, with_for_update=True, populate_existing=True)
    if sender is None or db.get(Account, req.to_account_id) is None:
        raise HTTPException(404, "account not found")
    if sender.balance_cents < req.amount_cents:
        raise HTTPException(422, "insufficient funds")

    sender.balance_cents -= req.amount_cents
    txn = Transaction(idempotency_key=key, **req.model_dump())
    db.add(txn)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request with the same key inserted first; our debit rolls back.
        db.rollback()
        existing = _find(db, key)
        if existing is None:
            raise
        return _same_request(existing, req), True
    return txn, False


def _find(db: Session, key: str) -> Transaction | None:
    return db.scalar(select(Transaction).where(Transaction.idempotency_key == key))


def _same_request(txn: Transaction, req: TransferRequest) -> Transaction:
    original = (txn.from_account_id, txn.to_account_id, txn.amount_cents)
    if original != (req.from_account_id, req.to_account_id, req.amount_cents):
        raise HTTPException(409, "Idempotency-Key was already used with a different request")
    return txn
