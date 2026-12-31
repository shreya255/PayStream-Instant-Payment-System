"""PayStream's event consumers. Each is idempotent: see app.events.consumers.process."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.events import schemas
from app.events.consumers import consumer
from app.events.schemas import Envelope
from app.models import (
    Account,
    AccountKind,
    Merchant,
    Notification,
    PaymentIntent,
    Role,
    Status,
    Transaction,
    TxnKind,
    User,
    utcnow,
)
from app.services import notifications, webhooks
from app.services.history import format_cents


def _owner(db: Session, account_id: int) -> tuple[Account, User | None]:
    account = db.get(Account, account_id)
    if account is None:
        return None, None
    user_id = account.user_id
    if user_id is None and account.kind == AccountKind.MERCHANT:  # a shop's owner
        user_id = db.scalar(select(Merchant.user_id).where(Merchant.account_id == account.id))
    return account, db.get(User, user_id) if user_id else None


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
    shop = payee_account.kind == AccountKind.MERCHANT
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
                    # A shop's payments open from the business page, not the owner's wallet.
                    transaction_id=None if user is payee and shop else txn.id,
                    dedupe_key=f"{event.event_id}:{user.id}:{kind}",
                )
            )

    topic, status = event.topic, getattr(data, "status", None)
    if topic == schemas.PAYMENT_COMPLETED and txn.kind == TxnKind.TOP_UP:
        note(
            payee, "funds_added", "Demo funds added", f"{amount} of demo funds are in your wallet."
        )
    elif topic == schemas.PAYMENT_COMPLETED and txn.kind == TxnKind.PAYOUT:
        note(payee, "money_received", "Settlement received", f"{amount} from your sales arrived.")
    elif topic == schemas.PAYMENT_COMPLETED:
        note(payer, "payment_sent", "Payment sent", f"You sent {amount} to {_name(payee_account)}.")
        note(
            payee,
            "money_received",
            "Money received",
            f"{_name(payer_account)} paid {payee_account.owner} {amount}."
            if shop
            else f"{_name(payer_account)} sent you {amount}.",
        )
        rows += _budget_alerts(db, txn, payer, payer_account)
    elif topic == schemas.PAYMENT_FAILED and status == Status.CANCELLED:
        why = (
            "was stopped by the security check"
            if data.previous_status == Status.ON_HOLD
            else "never reached the bank"
        )
        note(
            payer,
            "payment_failed",
            "Payment cancelled",
            f"Your {amount} payment to {_name(payee_account)} {why}. "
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
        to = _name(payee_account)
        if data.action == "verify":
            note(
                payer,
                "suspicious_payment",
                "Confirm your payment",
                f"Your {amount} payment to {to} ({ref}) looks unusual for your account. "
                "Open it and confirm it was you, or it will be cancelled and the money "
                "returned.",
            )
        elif data.action in ("hold", "review"):
            note(
                payer,
                "suspicious_payment",
                "Payment on hold",
                f"Your {amount} payment to {to} ({ref}) is held for a security check. "
                "The money stays reserved. If it wasn't you, cancel it and change your "
                "password.",
            )
        else:
            note(
                payer,
                "suspicious_payment",
                "Unusual payment",
                f"We noticed an unusual {amount} payment to {to} ({ref}). "
                "If it wasn't you, change your password.",
            )
        staff = db.scalars(
            select(User).where(User.role.in_([Role.ADMIN, Role.FRAUD_ANALYST]))
        ).all()
        score = f"risk {data.risk_score}, " if data.risk_score is not None else ""
        waiting = " It needs a decision." if data.action == "review" else ""
        for person in staff:
            note(
                person,
                "payment_flagged",
                "Payment flagged",
                f"{ref} for {amount} was flagged ({score}{data.band or 'rules'}).{waiting}",
            )
    return _pusher(rows)


def _budget_alerts(db: Session, txn: Transaction, payer: User | None, wallet: Account):
    """Tells the payer when a payment takes a budget to 80% or past 100% this month.
    Each level alerts once a month: the dedupe key carries the month."""
    from app.services import insights

    if payer is None:
        return []
    rows = []
    month = insights.month_key(txn.created_at)
    for budget, level in insights.crossed_budgets(db, payer, wallet):
        key = f"budget:{payer.id}:{budget['category']}:{month}:{level}"
        if db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
            continue
        spent, limit = format_cents(budget["spent_cents"]), format_cents(budget["budget_cents"])
        title = "Budget used up" if level == 100 else "Budget almost used"
        body = (
            f"{budget['label']}: {spent} spent of your {limit} budget this month."
            if level == 100
            else f"{budget['label']}: {spent} of {limit} spent, {budget['used_percent']}% "
            "of this month's budget."
        )
        rows.append(
            notifications.create(
                db, payer, "budget_alert", title, body, transaction_id=txn.id, dedupe_key=key
            )
        )
    return rows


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


@consumer(
    "merchant-webhooks",
    schemas.PAYMENT_COMPLETED,
    schemas.PAYMENT_FAILED,
    schemas.PAYMENT_REVERSED,
    schemas.FRAUD_DETECTED,
)
def merchant_webhooks(db: Session, event: Envelope):
    """Turns events about a merchant's payment into webhook events. Only stores them:
    the deliver_webhooks job sends them, so a slow shop never blocks other consumers."""
    data = event.typed_data()
    txn = db.get(Transaction, data.transaction_id)
    if txn is None or txn.payment_intent_id is None:
        return None
    intent = db.get(PaymentIntent, txn.payment_intent_id)
    merchant = db.get(Merchant, intent.merchant_id)
    body = {
        "payment_intent": intent.public_id,
        "amount_cents": txn.amount_cents,
        "currency": "USD",
        "description": intent.description,
        "order_ref": intent.order_ref,
        "reference": txn.reference,
    }
    if event.topic == schemas.PAYMENT_COMPLETED:
        type_, body = webhooks.COMPLETED, {**body, "status": "succeeded"}
    elif event.topic == schemas.PAYMENT_FAILED:
        type_, body = webhooks.FAILED, {**body, "status": "failed"}
    elif event.topic == schemas.PAYMENT_REVERSED and data.status == Status.REFUNDED:
        type_, body = webhooks.REFUNDED, {**body, "status": "refunded"}
    elif event.topic == schemas.FRAUD_DETECTED:
        # That it is being checked, not why: the score and reasons describe the customer.
        held = data.action not in (None, "approve")
        type_, body = webhooks.FRAUD, {**body, "status": "under_review" if held else "flagged"}
    else:
        return None  # a reversal follows a failure the merchant already heard about
    webhooks.record_event(db, merchant, type_, body, event.event_id)
    return None
