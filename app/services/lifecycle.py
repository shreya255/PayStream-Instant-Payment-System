"""The payment state machine. Every status change goes through transition(), which checks
the change is allowed, records it in the transaction's history and writes the matching
event to the outbox, all in the caller's database transaction.

    INITIATED -> VALIDATING -> PENDING -> PROCESSING -> COMPLETED -> REFUND_PENDING -> REFUNDED
                              ^   |  \\        |  \\
                              |   |   ON_HOLD  |   UNKNOWN -> COMPLETED
                              |   |   |   |    |      \\
                              |   v   v   |    v       v
                              | CANCELLED |  FAILED -> REVERSED
                              +-----------+

PENDING      money is held in the payer's wallet; not yet handed to the bank
ON_HOLD      the fraud check stopped it before the bank: waiting for the payer to
             confirm, a timed hold, or an analyst. Back to PENDING when cleared,
             CANCELLED (hold released) when not
PROCESSING   handed to the bank at least once
UNKNOWN      the bank did not answer and could not be checked: the money stays held
             until reconciliation learns what the bank did
CANCELLED    never reached the bank; the hold was released
FAILED       the bank confirmed it did not move the money (always followed by REVERSED
             in the same commit, which gives the hold back)

Requests rejected while validating (unknown payee, too little money) roll back whole,
so they leave no transaction behind and can be retried with the same Idempotency-Key.
"""

from sqlalchemy.orm import Session

from app.context import get_correlation_id
from app.events import schemas
from app.events.outbox import enqueue
from app.models import Status, Transaction, TransactionEvent, utcnow


class IllegalTransition(ValueError):
    pass


TRANSITIONS: dict[str, set[str]] = {
    Status.INITIATED: {Status.VALIDATING},
    Status.VALIDATING: {Status.PENDING},
    Status.PENDING: {Status.PROCESSING, Status.CANCELLED, Status.ON_HOLD},
    Status.ON_HOLD: {Status.PENDING, Status.CANCELLED},
    Status.PROCESSING: {Status.COMPLETED, Status.UNKNOWN, Status.FAILED},
    Status.UNKNOWN: {Status.COMPLETED, Status.FAILED},
    Status.FAILED: {Status.REVERSED},
    Status.COMPLETED: {Status.REFUND_PENDING},
    Status.REFUND_PENDING: {Status.REFUNDED},
}
FINAL = frozenset({Status.CANCELLED, Status.REVERSED, Status.REFUNDED})
# The payer's money is reserved, waiting on the outcome.
HOLDING = frozenset({Status.PENDING, Status.ON_HOLD, Status.PROCESSING, Status.UNKNOWN})
UNSUCCESSFUL = frozenset({Status.FAILED, Status.REVERSED, Status.CANCELLED})

# Which outbox topic each new status publishes to. Others publish nothing.
_TOPIC = {
    Status.PENDING: schemas.PAYMENT_INITIATED,
    Status.COMPLETED: schemas.PAYMENT_COMPLETED,
    Status.FAILED: schemas.PAYMENT_FAILED,
    Status.CANCELLED: schemas.PAYMENT_FAILED,
    Status.REVERSED: schemas.PAYMENT_REVERSED,
    Status.REFUNDED: schemas.PAYMENT_REVERSED,
}


def can_transition(old: str | None, new: str) -> bool:
    return new in TRANSITIONS.get(old, set())


def start(db: Session, txn: Transaction, actor: str = "system") -> None:
    """Records a new transaction's first status. Call after the row has an id."""
    txn.status = Status.INITIATED
    txn.updated_at = utcnow()
    _history(db, txn, None, Status.INITIATED, "request received", actor)


def transition(
    db: Session,
    txn: Transaction,
    new: Status,
    *,
    reason: str | None = None,
    actor: str = "system",
) -> None:
    old = txn.status
    if not can_transition(old, new):
        raise IllegalTransition(f"illegal transition {old} -> {new}")
    txn.status = new
    txn.updated_at = utcnow()
    if new in (Status.FAILED, Status.CANCELLED) and reason:
        txn.failure_reason = reason[:200]
    if new != Status.UNKNOWN:
        txn.next_reconcile_at = None
    if new in FINAL or new == Status.COMPLETED:
        txn.needs_review = False
    _history(db, txn, old, new, reason, actor)
    if txn.payment_intent_id is not None:
        from app.services import gateway

        gateway.sync_intent(db, txn, new)
    # Both people's dashboards show this payment's status.
    db.info.setdefault("touched_wallets", set()).update((txn.from_account_id, txn.to_account_id))

    topic = _TOPIC.get(new)
    if new == Status.UNKNOWN:
        enqueue(
            db,
            schemas.RECONCILIATION_REQUESTED,
            txn.id,
            schemas.ReconciliationRequestedData(
                transaction_id=txn.id,
                reference=txn.reference,
                reason=reason or "bank outcome unknown",
                requested_by=actor,
            ),
        )
    elif topic:
        enqueue(db, topic, txn.id, payment_data(txn, old, reason))


def payment_data(txn: Transaction, previous: str | None, reason: str | None):
    return schemas.PaymentData(
        transaction_id=txn.id,
        reference=txn.reference,
        kind=txn.kind,
        status=txn.status,
        previous_status=previous,
        amount_cents=txn.amount_cents,
        from_account_id=txn.from_account_id,
        to_account_id=txn.to_account_id,
        reason=reason,
    )


def _history(
    db: Session, txn: Transaction, old: str | None, new: str, reason: str | None, actor: str
) -> None:
    db.add(
        TransactionEvent(
            transaction_id=txn.id,
            from_status=old,
            to_status=new,
            reason=(reason or None) and reason[:200],
            actor=actor[:40],
            correlation_id=get_correlation_id(),
        )
    )
