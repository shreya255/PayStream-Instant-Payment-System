"""PayStream's event consumers. Each is idempotent: see app.events.consumers.process."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.events import schemas
from app.events.consumers import consumer
from app.events.schemas import Envelope
from app.models import Account, AccountKind, Notification, Role, Status, Transaction, User, utcnow
from app.services import notifications
from app.services.history import format_cents


def _owner(db: Session, account_id: int) -> tuple[Account, User | None]:
    account = db.get(Account, account_id)
    user = db.get(User, account.user_id) if account and account.user_id else None
    return account, user


def _name(account: Account) -> str:
    return "PayStream demo funds" if account.kind == AccountKind.SYSTEM else account.owner


def _pusher(rows: list[Notification]):
    """After commit: push each new notification to its user's open browsers."""
    rows = [r for r in rows if r is not None]
    if not rows:
        return None
    messages = [(r.user_id, notifications.as_message(r)) for r in rows]

    def push() -> None:
        from app.realtime import hub

        for user_id, message in messages:
            hub.push(user_id, message)

    return push


@consumer(
    "notifier",
    schemas.PAYMENT_COMPLETED,
    schemas.PAYMENT_FAILED,
    schemas.PAYMENT_REVERSED,
    schemas.RECONCILIATION_REQUESTED,
    schemas.FRAUD_DETECTED,
)
def notify(db: Session, event: Envelope):
    """Turns payment events into notifications for the people involved."""
    data = event.typed_data()
    txn = db.get(Transaction, data.transaction_id)
    if txn is None:
        return None
    payer_account, payer = _owner(db, txn.from_account_id)
    payee_account, payee = _owner(db, txn.to_account_id)
    amount = format_cents(txn.amount_cents)
    ref = txn.reference or f"PS-{txn.id:08d}"
    rows: list[Notification | None] = []

    def note(user: User | None, kind: str, title: str, body: str) -> None:
        if user is not None:
            rows.append(
                notifications.create(
                    db,
                    user,
                    kind,
                    title,
                    body,
                    transaction_id=txn.id,
                    dedupe_key=f"{event.event_id}:{user.id}:{kind}",
                )
            )

    topic, status = event.topic, getattr(data, "status", None)
    if topic == schemas.PAYMENT_COMPLETED and txn.kind == "TOP_UP":
        note(
            payee, "funds_added", "Demo funds added", f"{amount} of demo funds are in your wallet."
        )
    elif topic == schemas.PAYMENT_COMPLETED:
        note(payer, "payment_sent", "Payment sent", f"You sent {amount} to {_name(payee_account)}.")
        note(
            payee,
            "money_received",
            "Money received",
            f"{_name(payer_account)} sent you {amount}.",
        )
    elif topic == schemas.PAYMENT_FAILED and status == Status.CANCELLED:
        note(
            payer,
            "payment_failed",
            "Payment cancelled",
            f"Your {amount} payment to {_name(payee_account)} never reached the bank. "
            "The money is back in your wallet.",
        )
    elif topic == schemas.PAYMENT_REVERSED and status == Status.REVERSED:
        note(
            payer,
            "payment_failed",
            "Payment failed",
            f"Your {amount} payment to {_name(payee_account)} didn't go through. "
            "The money is back in your wallet.",
        )
    elif topic == schemas.PAYMENT_REVERSED and status == Status.REFUNDED:
        note(
            payer,
            "refund_received",
            "Refund received",
            f"{_name(payee_account)} refunded {amount}.",
        )
        note(
            payee, "refund_sent", "Refund sent", f"You refunded {amount} to {_name(payer_account)}."
        )
    elif topic == schemas.RECONCILIATION_REQUESTED:
        note(
            payer,
            "payment_pending",
            "Payment pending",
            f"Your {amount} payment to {_name(payee_account)} is waiting for the bank to "
            "confirm it. The money is held until then.",
        )
    elif topic == schemas.FRAUD_DETECTED:
        note(
            payer,
            "suspicious_payment",
            "Unusual payment",
            f"We noticed an unusual {amount} payment to {_name(payee_account)} ({ref}). "
            "If it wasn't you, change your password.",
        )
        admins = db.scalars(select(User).where(User.role == Role.ADMIN)).all()
        for admin in admins:
            note(
                admin,
                "payment_flagged",
                "Payment flagged",
                f"{ref} for {amount} was flagged: {', '.join(data.reasons)}.",
            )
    return _pusher(rows)


@consumer("delivery", schemas.NOTIFICATION_REQUESTED)
def deliver(db: Session, event: Envelope):
    """Delivers a stored notification: an email copy when SMTP is configured.

    The in-app copy is already stored and pushed live by the notifier. Email is sent
    after this event is marked processed, so a slow mail server never blocks other events.
    """
    data = event.typed_data()
    if not notifications.email_enabled():
        return None

    def send() -> None:
        from app.db import SessionLocal

        with SessionLocal() as session:
            notifications.email_copy(session, data.notification_id)

    return send


@consumer("reconciliation-scheduler", schemas.RECONCILIATION_REQUESTED)
def schedule_check(db: Session, event: Envelope):
    """Makes sure a payment whose outcome is unknown is on the reconciler's schedule."""
    data = event.typed_data()
    txn = db.get(Transaction, data.transaction_id, with_for_update=True)
    if txn is None or txn.status != Status.UNKNOWN or txn.needs_review:
        return None
    if data.check_now or txn.next_reconcile_at is None:
        txn.next_reconcile_at = utcnow()
    return None
