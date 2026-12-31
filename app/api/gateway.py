"""The merchant API (called by a shop's server with a test key) and hosted checkout
(called by the PayStream web app for the customer)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import select

from app.api.deps import CurrentUser, Db, KeyMerchant, Wallet
from app.api.limits import enforce, ip_of
from app.api.v1 import _check_pin
from app.models import (
    Account,
    CheckoutSession,
    IntentStatus,
    Merchant,
    PaymentIntent,
    Transaction,
    utcnow,
)
from app.schemas import TxnView
from app.schemas.merchant import (
    ApiRefundIn,
    ApiRefundOut,
    CheckoutOut,
    IntentIn,
    IntentOut,
    IntentPage,
    PayIn,
    PublicLinkOut,
    SessionIn,
    SessionOut,
    StartOut,
)
from app.services import audit, devices, gateway, history, refunds, settlement

api = APIRouter(prefix="/api/v1/gateway", tags=["Merchant API (test keys)"])
checkout = APIRouter(prefix="/api/v1", tags=["Checkout"])
Key = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=64,
        description="A new random value per order. Send the same value again when retrying.",
    ),
]
Bank = Annotated[settlement.Bank, Depends(settlement.get_bank)]


def _intent_out(db: Db, i: PaymentIntent) -> IntentOut:
    txn = db.get(Transaction, i.transaction_id) if i.transaction_id else None
    return IntentOut(
        id=i.public_id,
        amount_cents=i.amount_cents,
        description=i.description,
        order_ref=i.order_ref,
        status=i.status,
        attempts=i.attempts,
        last_error=i.last_error,
        reference=txn.reference if txn else None,
        created_at=i.created_at,
        succeeded_at=i.succeeded_at,
    )


def intent_page(db: Db, m: Merchant, before: str | None, limit: int) -> IntentPage:
    query = select(PaymentIntent).where(PaymentIntent.merchant_id == m.id)
    if before:
        query = query.where(PaymentIntent.id < gateway.find_intent(db, m.id, before).id)
    rows = db.scalars(query.order_by(PaymentIntent.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return IntentPage(
        items=[_intent_out(db, i) for i in page],
        next_before=page[-1].public_id if len(rows) > limit else None,
    )


def _status(session: CheckoutSession, intent: PaymentIntent) -> str:
    if intent.status in (IntentStatus.SUCCEEDED, IntentStatus.REFUNDED):
        return "complete"
    if intent.status == IntentStatus.CANCELED or session.expires_at <= utcnow():
        return "expired"
    return "open"


def _session_out(session: CheckoutSession, intent: PaymentIntent) -> SessionOut:
    return SessionOut(
        id=session.public_id,
        url=gateway.checkout_url(session),
        payment_intent=intent.public_id,
        status=_status(session, intent),
        expires_at=session.expires_at,
    )


# --- the merchant API ------------------------------------------------------------------


@api.post("/payment_intents", response_model=IntentOut, status_code=201)
def create_intent(body: IntentIn, response: Response, key: Key, db: Db, m: KeyMerchant):
    """Says what you want to collect. Then create a checkout session for it."""
    intent, replayed = gateway.create_intent(
        db, m, key, body.amount_cents, body.description, body.order_ref
    )
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return _intent_out(db, intent)


@api.get("/payment_intents", response_model=IntentPage)
def list_intents(
    db: Db,
    m: KeyMerchant,
    before: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return intent_page(db, m, before, limit)


@api.get("/payment_intents/{intent_id}", response_model=IntentOut)
def get_intent(intent_id: str, db: Db, m: KeyMerchant):
    return _intent_out(db, gateway.find_intent(db, m.id, intent_id))


@api.post("/payment_intents/{intent_id}/cancel", response_model=IntentOut)
def cancel_intent(intent_id: str, db: Db, m: KeyMerchant):
    """Cancels an intent nobody has paid."""
    intent = gateway.cancel_intent(db, gateway.find_intent(db, m.id, intent_id))
    return _intent_out(db, intent)


@api.post("/checkout_sessions", response_model=SessionOut, status_code=201)
def create_session(body: SessionIn, db: Db, m: KeyMerchant, key: Key):
    """A page where a customer pays. Send them to its url. Lasts one hour."""
    if (body.payment_intent is None) == (body.amount_cents is None):
        raise HTTPException(422, "Send either payment_intent or amount_cents.")
    if body.payment_intent:
        intent = gateway.find_intent(db, m.id, body.payment_intent)
    else:
        intent, _ = gateway.create_intent(
            db, m, key, body.amount_cents, body.description, body.order_ref
        )
    session = gateway.create_session(db, intent, body.success_url, body.cancel_url)
    return _session_out(session, intent)


@api.get("/checkout_sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: Db, m: KeyMerchant):
    session, intent, owner = gateway.find_session(db, session_id)
    if owner.id != m.id:
        raise HTTPException(404, "This checkout doesn't exist.")
    return _session_out(session, intent)


@api.post("/refunds", response_model=ApiRefundOut, status_code=201)
def refund(body: ApiRefundIn, request: Request, db: Db, m: KeyMerchant):
    """Refunds a paid intent in full."""
    intent = gateway.find_intent(db, m.id, body.payment_intent)
    if intent.transaction_id is None:
        raise HTTPException(409, "This payment intent has not been paid.")
    txn = refunds.request(db, intent.transaction_id, m.account_id, m.user_id)
    audit.record(
        db,
        "merchant.refund",
        actor_user_id=m.user_id,
        target_type="transaction",
        target_id=txn.id,
        request=request,
        details={"via": "api"},
    )
    db.commit()
    return ApiRefundOut(
        payment_intent=intent.public_id,
        amount_cents=txn.amount_cents,
        status="succeeded" if txn.status == "REFUNDED" else "pending",
    )


# --- hosted checkout ---------------------------------------------------------------------


def _checkout_out(db: Db, session: CheckoutSession, intent: PaymentIntent, m: Merchant):
    shop = db.get(Account, m.account_id)
    paid = intent.status == IntentStatus.SUCCEEDED
    return CheckoutOut(
        id=session.public_id,
        merchant_name=shop.owner,
        merchant_handle=shop.handle,
        merchant_website=m.website,
        support_email=m.support_email,
        amount_cents=intent.amount_cents,
        description=intent.description,
        status=intent.status,
        expired=session.expires_at <= utcnow(),
        available=gateway.can_take_payments(db, m),
        expires_at=session.expires_at,
        last_error=intent.last_error,
        success_url=session.success_url if paid else None,
        cancel_url=None if paid else session.cancel_url,
    )


@checkout.get("/checkout/{session_id}", response_model=CheckoutOut)
def get_checkout(session_id: str, request: Request, db: Db):
    """What is being paid for, and to whom. Needs no sign-in: the id is the permission."""
    enforce("checkout", ip_of(request))
    return _checkout_out(db, *gateway.find_session(db, session_id))


@checkout.post("/checkout/{session_id}/pay", response_model=TxnView, status_code=201)
def pay_checkout(
    session_id: str,
    body: PayIn,
    request: Request,
    response: Response,
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
    bank: Bank,
):
    """Pays from your PayStream wallet. Pressing it twice still pays once."""
    enforce("payment", user.id)
    _check_pin(db, user, body.pin, request, "checkout")
    try:
        txn, replayed = gateway.pay_session(
            db, session_id, user, wallet, bank, devices.fingerprint(request)
        )
    except HTTPException as exc:
        if exc.detail == "insufficient funds":
            raise HTTPException(422, "Your balance is too low for this payment.") from exc
        raise
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        audit.record(
            db,
            "payment.submit",
            actor_user_id=user.id,
            target_type="transaction",
            target_id=txn.id,
            request=request,
            details={"amount_cents": txn.amount_cents, "status": txn.status, "via": "checkout"},
        )
        db.commit()
    return history.get_view(db, txn.id, wallet.id)


@checkout.get("/payment-links/{link_id}", response_model=PublicLinkOut)
def get_link(link_id: str, request: Request, db: Db):
    enforce("checkout", ip_of(request))
    link, m = gateway.find_link(db, link_id)
    shop = db.get(Account, m.account_id)
    return PublicLinkOut(
        id=link.public_id,
        title=link.title,
        amount_cents=link.amount_cents,
        merchant_name=shop.owner,
        merchant_handle=shop.handle,
        available=link.active and gateway.can_take_payments(db, m),
    )


@checkout.post("/payment-links/{link_id}/checkout", response_model=StartOut, status_code=201)
def start_from_link(link_id: str, db: Db, user: CurrentUser, key: Key):
    """Starts a checkout from a payment link."""
    enforce("payment", user.id)
    link, m = gateway.find_link(db, link_id)
    if not link.active or not gateway.can_take_payments(db, m):
        raise HTTPException(409, "This payment link is turned off.")
    # The customer's key is scoped to them, so nobody can land in someone else's checkout.
    intent, _ = gateway.create_intent(
        db, m, f"link:{user.id}:{key}", link.amount_cents, link.title, None, link
    )
    return StartOut(checkout_id=gateway.create_session(db, intent).public_id)
