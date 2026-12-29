"""Accepting a payment: checks, the hold on the payer's money, the fraud check, and the
hand-off to settlement.

reserve() is one database transaction. It locks the payer's wallet row, checks the
balance, records the payment and posts the RESERVE journal, so two payments racing for
the same money queue on that lock and the second sees the first one's hold. The CHECK
constraints on wallet and ledger balances back this up: a balance that would go negative
fails the whole transaction.
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.context import get_correlation_id
from app.db import with_retries
from app.models import Account, Status, Transaction, TxnKind
from app.schemas import TransferRequest
from app.services import ledger, lifecycle
from app.services.settlement import Bank, complete_internal, settle


def reference(txn_id: int) -> str:
    return f"PS-{txn_id:08d}"


def submit(
    db: Session,
    key: str,
    req: TransferRequest,
    bank: Bank,
    description: str | None = None,
    device_id: str | None = None,
    screen: bool = True,
) -> tuple[Transaction, bool]:
    """Returns (txn, replayed). A replay returns the stored txn and touches nothing.

    The fraud check runs after the money is held and before the bank sees the payment.
    A payment it holds comes back ON_HOLD; see app.services.risk."""
    txn, replayed = reserve(db, key, req, description, device_id=device_id)
    if replayed:
        return txn, True
    if screen:
        from app.services import risk

        txn = risk.screen(db, txn)
        if txn.status != Status.PENDING:
            return txn, False
    return settle(db, txn, bank), False


def top_up(db: Session, key: str, req: TransferRequest) -> tuple[Transaction, bool]:
    """Demo funds: moves money from the demo reserve without going through the bank."""
    txn, replayed = reserve(db, key, req, "Demo funds", TxnKind.TOP_UP)
    return (txn, True) if replayed else (complete_internal(db, txn), False)


def reserve(
    db: Session,
    key: str,
    req: TransferRequest,
    description: str | None = None,
    kind: TxnKind = TxnKind.TRANSFER,
    device_id: str | None = None,
) -> tuple[Transaction, bool]:
    """Holds the payer's money and records a PENDING payment. Returns (txn, replayed)."""
    return with_retries(db, lambda: _reserve(db, key, req, description, kind, device_id))


def _reserve(
    db: Session,
    key: str,
    req: TransferRequest,
    description: str | None,
    kind: TxnKind,
    device_id: str | None,
) -> tuple[Transaction, bool]:
    existing = _find(db, key)
    if existing:
        return _same_request(db, existing, req, description), True

    # SELECT ... FOR UPDATE: the payer's row stays locked until commit or rollback
    sender = db.get(Account, req.from_account_id, with_for_update=True, populate_existing=True)
    payee = db.get(Account, req.to_account_id)
    if sender is None or payee is None:
        db.rollback()
        raise HTTPException(404, "account not found")
    if sender.balance_cents < req.amount_cents:
        db.rollback()
        raise HTTPException(422, "insufficient funds")

    txn = Transaction(
        idempotency_key=key,
        description=description,
        kind=kind,
        status=Status.INITIATED,
        correlation_id=get_correlation_id(),
        device_id=device_id,
        **req.model_dump(),
    )
    db.add(txn)
    try:
        db.flush()
    except IntegrityError:
        # A concurrent request with the same key got there first.
        db.rollback()
        existing = _find(db, key)
        if existing is None:
            raise
        return _same_request(db, existing, req, description), True

    txn.reference = reference(txn.id)
    # Who asked: the payer, or for demo funds (paid from a system account) the payee.
    requester = sender.user_id or payee.user_id
    lifecycle.start(db, txn, actor=f"user:{requester}" if requester else "system")
    lifecycle.transition(db, txn, Status.VALIDATING, reason="checking payer, payee and balance")
    lifecycle.transition(db, txn, Status.PENDING, reason="money held in the payer's wallet")
    try:
        ledger.reserve(db, txn)
    except ledger.NegativeBalance as exc:
        db.rollback()
        raise HTTPException(422, "insufficient funds") from exc
    db.commit()
    return txn, False


def _find(db: Session, key: str) -> Transaction | None:
    return db.scalar(select(Transaction).where(Transaction.idempotency_key == key))


def _same_request(
    db: Session, txn: Transaction, req: TransferRequest, description: str | None
) -> Transaction:
    original = (txn.from_account_id, txn.to_account_id, txn.amount_cents, txn.description)
    if original != (req.from_account_id, req.to_account_id, req.amount_cents, description):
        db.rollback()
        raise HTTPException(409, "Idempotency-Key was already used with a different request")
    db.commit()  # end the read
    return txn
