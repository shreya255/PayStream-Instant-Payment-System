"""The merchant gateway: test API keys, payment intents, checkout, links, settlements.

It adds no second way to move money. Paying an intent is an ordinary payment (same fraud
check, bank, ledger, outbox and reconciliation) that carries the intent's id, and every
status change of that payment updates the intent in the same database transaction
(sync_intent, called by app.services.lifecycle). An intent takes one payment at a time:
transfers.reserve locks it, so two customers, or a double click, cannot both pay it.
"""

import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Account,
    AccountKind,
    ApiKey,
    CheckoutSession,
    IntentStatus,
    Merchant,
    MerchantStatus,
    PaymentIntent,
    PaymentLink,
    Status,
    Transaction,
    TxnKind,
    User,
    utcnow,
)
from app.schemas import TransferRequest
from app.services import transfers
from app.services.users import handle_taken

KEY_PREFIX = "sk_test_"  # every key is a test key: PayStream has no live mode
SESSION_LIFE = timedelta(hours=1)
ROTATION_GRACE = timedelta(hours=24)
MAX_KEYS = 10
IN_FLIGHT = (Status.PENDING, Status.ON_HOLD, Status.PROCESSING, Status.UNKNOWN)


def new_id(prefix: str, size: int = 18) -> str:
    return f"{prefix}_{secrets.token_urlsafe(size)}"


# --- merchants --------------------------------------------------------------------


def merchant_of(db: Session, user: User) -> Merchant | None:
    return db.scalar(select(Merchant).where(Merchant.user_id == user.id))


def register(
    db: Session,
    user: User,
    *,
    name: str,
    handle: str,
    category: str,
    website: str | None,
    support_email: str | None,
) -> Merchant:
    if merchant_of(db, user) is not None:
        raise HTTPException(409, "You already have a business account.")
    if handle_taken(db, handle):
        raise HTTPException(409, f"The handle @{handle} is taken. Choose another.")
    # No user_id on the wallet: it belongs to the business, and the owner reaches it
    # through the merchant record only.
    account = Account(
        owner=name,
        balance_cents=0,
        handle=handle,
        kind=AccountKind.MERCHANT,
        merchant_category=category,
    )
    db.add(account)
    try:
        db.flush()
        merchant = Merchant(
            public_id=new_id("mer"),
            user_id=user.id,
            account_id=account.id,
            website=website,
            support_email=support_email,
        )
        db.add(merchant)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "That handle was just taken. Try again.") from exc
    return merchant


# --- API keys -----------------------------------------------------------------------


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(db: Session, merchant: Merchant, name: str) -> tuple[ApiKey, str]:
    """Returns (row, the key). The key itself is shown once and never stored."""
    if len(live_keys(db, merchant.id)) >= MAX_KEYS:
        raise HTTPException(409, f"You can have {MAX_KEYS} keys at a time. Revoke one first.")
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    row = ApiKey(merchant_id=merchant.id, name=name, key_hash=_digest(key), last4=key[-4:])
    db.add(row)
    db.flush()
    return row, key


def usable(row: ApiKey, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return row.revoked_at is None and (row.expires_at is None or row.expires_at > now)


def live_keys(db: Session, merchant_id: int) -> list[ApiKey]:
    rows = db.scalars(select(ApiKey).where(ApiKey.merchant_id == merchant_id).order_by(ApiKey.id))
    return [r for r in rows if usable(r)]


def rotate_key(db: Session, merchant: Merchant, row: ApiKey) -> tuple[ApiKey, str]:
    """A replacement key. The old one keeps working for a day, so a shop can switch."""
    if not usable(row) or row.expires_at is not None:
        raise HTTPException(409, "This key was already rotated or revoked.")
    row.expires_at = utcnow() + ROTATION_GRACE
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    new = ApiKey(merchant_id=merchant.id, name=row.name, key_hash=_digest(key), last4=key[-4:])
    db.add(new)
    db.flush()
    return new, key


def merchant_for_key(db: Session, key: str) -> Merchant | None:
    if not key.startswith(KEY_PREFIX):
        return None
    row = db.scalar(select(ApiKey).where(ApiKey.key_hash == _digest(key)))
    if row is None or not usable(row):
        return None
    now = utcnow()
    if row.last_used_at is None or row.last_used_at < now - timedelta(minutes=1):
        db.commit()  # end the read before writing
        row.last_used_at = now
        db.commit()
    return db.get(Merchant, row.merchant_id)


# --- intents, sessions and links ----------------------------------------------------


def create_intent(
    db: Session,
    merchant: Merchant,
    key: str,
    amount_cents: int,
    description: str | None = None,
    order_ref: str | None = None,
    link: PaymentLink | None = None,
) -> tuple[PaymentIntent, bool]:
    """Returns (intent, replayed). Commits."""
    if link is not None:  # scoped by the caller; hashed to fit, and apart from API keys
        key = "link:" + hashlib.sha256(f"{link.id}:{key}".encode()).hexdigest()[:56]

    def existing() -> PaymentIntent | None:
        found = db.scalar(
            select(PaymentIntent).where(
                PaymentIntent.merchant_id == merchant.id, PaymentIntent.idempotency_key == key
            )
        )
        if found and (found.amount_cents, found.description, found.order_ref) != (
            amount_cents,
            description,
            order_ref,
        ):
            raise HTTPException(409, "Idempotency-Key was already used with a different request")
        return found

    if found := existing():
        return found, True
    intent = PaymentIntent(
        public_id=new_id("pi_test"),
        merchant_id=merchant.id,
        payment_link_id=link.id if link else None,
        amount_cents=amount_cents,
        description=description,
        order_ref=order_ref,
        idempotency_key=key,
    )
    db.add(intent)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if found := existing():
            return found, True
        raise
    return intent, False


def find_intent(db: Session, merchant_id: int, public_id: str) -> PaymentIntent:
    intent = db.scalar(select(PaymentIntent).where(PaymentIntent.public_id == public_id))
    if intent is None or intent.merchant_id != merchant_id:
        raise HTTPException(404, "Payment intent not found.")
    return intent


def cancel_intent(db: Session, intent: PaymentIntent) -> PaymentIntent:
    locked = db.get(PaymentIntent, intent.id, with_for_update=True, populate_existing=True)
    if locked.status == IntentStatus.CANCELED:
        db.commit()
        return locked
    if locked.status != IntentStatus.REQUIRES_PAYMENT:
        db.rollback()
        raise HTTPException(409, f"This payment is {locked.status}; it can't be cancelled.")
    locked.status = IntentStatus.CANCELED
    locked.updated_at = utcnow()
    db.commit()
    return locked


def create_session(
    db: Session,
    intent: PaymentIntent,
    success_url: str | None = None,
    cancel_url: str | None = None,
) -> CheckoutSession:
    if intent.status != IntentStatus.REQUIRES_PAYMENT:
        raise HTTPException(409, f"This payment is {intent.status}; it can't be paid again.")
    session = CheckoutSession(
        public_id=new_id("cs_test", 24),
        payment_intent_id=intent.id,
        success_url=success_url,
        cancel_url=cancel_url,
        expires_at=utcnow() + SESSION_LIFE,
    )
    db.add(session)
    db.commit()
    return session


def checkout_url(session: CheckoutSession) -> str:
    return f"{settings.public_url.rstrip('/')}/checkout/{session.public_id}"


def link_url(link: PaymentLink) -> str:
    return f"{settings.public_url.rstrip('/')}/l/{link.public_id}"


def find_session(db: Session, public_id: str) -> tuple[CheckoutSession, PaymentIntent, Merchant]:
    row = db.execute(
        select(CheckoutSession, PaymentIntent, Merchant)
        .join(PaymentIntent, PaymentIntent.id == CheckoutSession.payment_intent_id)
        .join(Merchant, Merchant.id == PaymentIntent.merchant_id)
        .where(CheckoutSession.public_id == public_id)
    ).first()
    if row is None:
        raise HTTPException(404, "This checkout doesn't exist.")
    return tuple(row)


def find_link(db: Session, public_id: str) -> tuple[PaymentLink, Merchant]:
    row = db.execute(
        select(PaymentLink, Merchant)
        .join(Merchant, Merchant.id == PaymentLink.merchant_id)
        .where(PaymentLink.public_id == public_id)
    ).first()
    if row is None:
        raise HTTPException(404, "This payment link doesn't exist.")
    return tuple(row)


def can_take_payments(db: Session, merchant: Merchant) -> bool:
    owner = db.get(User, merchant.user_id)
    return merchant.status == MerchantStatus.ACTIVE and owner.suspended_at is None


def pay_session(
    db: Session, public_id: str, user: User, wallet: Account, bank, device_id: str | None
) -> tuple[Transaction, bool]:
    """Pays a checkout from the customer's wallet. Returns (transaction, replayed)."""
    session, intent, merchant = find_session(db, public_id)
    mine = (
        intent.transaction_id is not None
        and db.get(Transaction, intent.transaction_id).from_account_id == wallet.id
    )
    if session.expires_at <= utcnow() and not (
        mine and intent.status != IntentStatus.REQUIRES_PAYMENT
    ):
        raise HTTPException(409, "This checkout has expired. Go back to the shop and start again.")
    if merchant.user_id == user.id:
        raise HTTPException(422, "You can't pay your own business.")
    req = TransferRequest(
        from_account_id=wallet.id,
        to_account_id=merchant.account_id,
        amount_cents=intent.amount_cents,
    )
    return transfers.submit(
        db, "", req, bank, intent.description, device_id=device_id, intent_id=intent.id
    )


# --- keeping intents in step ----------------------------------------------------------


def sync_intent(db: Session, txn: Transaction, new: str) -> None:
    """Called on every status change of a payment that pays an intent, inside the same
    database transaction, so a merchant never sees a status the money doesn't match."""
    db.flush()
    intent = db.get(
        PaymentIntent, txn.payment_intent_id, with_for_update=True, populate_existing=True
    )
    if intent is None or intent.transaction_id != txn.id:
        return  # an earlier, failed try: the intent has moved on
    if new in IN_FLIGHT:
        intent.status = IntentStatus.PROCESSING
        intent.last_error = None
    elif new == Status.COMPLETED:
        intent.status = IntentStatus.SUCCEEDED
        intent.succeeded_at = utcnow()
    elif new == Status.REFUNDED:
        intent.status = IntentStatus.REFUNDED
    elif new in (Status.CANCELLED, Status.REVERSED):
        intent.status = IntentStatus.REQUIRES_PAYMENT  # it can be tried again
        intent.last_error = "The payment didn't go through. No money was taken."
    else:
        return
    intent.updated_at = utcnow()


# --- settlements and figures ----------------------------------------------------------


def settle_to_owner(
    db: Session, merchant: Merchant, owner_wallet: Account, key: str, amount_cents: int
) -> tuple[Transaction, bool]:
    """Moves sales money from the shop's wallet to the owner's own wallet."""
    req = TransferRequest(
        from_account_id=merchant.account_id,
        to_account_id=owner_wallet.id,
        amount_cents=amount_cents,
    )
    return transfers.pay_out(db, key, req)


def figures(db: Session, merchant: Merchant, days: int = 30) -> dict:
    """Sales figures from the shop wallet's real transactions, plus how checkouts ended."""
    account = db.get(Account, merchant.account_id)
    today = utcnow().date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time())
    sales = db.execute(
        select(Transaction.amount_cents, Transaction.status, Transaction.created_at).where(
            Transaction.to_account_id == account.id,
            Transaction.kind == TxnKind.TRANSFER,
            Transaction.created_at >= since,
        )
    ).all()
    paid_states = (Status.COMPLETED, Status.REFUND_PENDING, Status.REFUNDED)
    by_day = {(first + timedelta(days=n)).isoformat(): 0 for n in range(days)}
    gross = refunded = count = 0
    failed = pending = 0
    for cents, status, created in sales:
        if status in paid_states:
            count += 1
            gross += cents
            if status == Status.COMPLETED:
                by_day[created.date().isoformat()] += cents
            else:
                refunded += cents
        elif status in IN_FLIGHT:
            pending += 1
        else:
            failed += 1
    intents = dict(
        db.execute(
            select(PaymentIntent.status, func.count())
            .where(PaymentIntent.merchant_id == merchant.id, PaymentIntent.created_at >= since)
            .group_by(PaymentIntent.status)
        ).all()
    )
    settled = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
            Transaction.from_account_id == account.id,
            Transaction.kind == TxnKind.PAYOUT,
            Transaction.status == Status.COMPLETED,
        )
    )
    return {
        "days": days,
        "available_cents": account.balance_cents,
        "held_cents": account.reserved_cents,
        "settled_cents": settled,
        "gross_cents": gross,
        "refunded_cents": refunded,
        "net_cents": gross - refunded,
        "sales": count,
        "failed": failed,
        "pending": pending,
        "average_cents": gross // count if count else None,
        "daily": [{"date": d, "cents": c} for d, c in by_day.items()],
        "checkouts": {s.value: intents.get(s.value, 0) for s in IntentStatus},
    }
