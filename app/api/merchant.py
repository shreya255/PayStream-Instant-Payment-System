"""A signed-in owner's business: profile, keys, links, payments, settlements, webhooks.

Every route works on the caller's own merchant (OwnMerchant). Ids belonging to another
merchant answer 404, the same as ids that don't exist.
"""

import json
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select

from app.api.deps import CurrentUser, Db, OwnMerchant, Wallet
from app.api.limits import enforce
from app.api.v1 import Filter, _check_pin
from app.models import (
    Account,
    ApiErrorLog,
    ApiKey,
    IntentStatus,
    Merchant,
    PaymentIntent,
    PaymentLink,
    Transaction,
    WebhookAttempt,
    WebhookDelivery,
    WebhookEndpoint,
    WebhookEvent,
    utcnow,
)
from app.schemas import RefundIn, TxnPage, TxnView
from app.schemas.merchant import (
    ApiErrorOut,
    AttemptOut,
    DeliveryOut,
    EndpointIn,
    EndpointOut,
    EndpointPatch,
    EventOut,
    FiguresOut,
    IntentPage,
    KeyIn,
    KeyOut,
    LinkIn,
    LinkOut,
    LinkPatch,
    MerchantIn,
    MerchantOut,
    MerchantPatch,
    MerchantPaymentOut,
    MerchantPaymentPage,
    NewKeyOut,
    SecretOut,
    SettleIn,
)
from app.services import audit, gateway, history, refunds, webhooks
from app.services.history import HistoryFilter

router = APIRouter(prefix="/api/v1/merchant", tags=["Business account"])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=64)]
MAX_ENDPOINTS = 5


def _out(db: Db, m: Merchant) -> MerchantOut:
    account = db.get(Account, m.account_id)
    return MerchantOut(
        id=m.public_id,
        name=account.owner,
        handle=account.handle,
        category=account.merchant_category,
        website=m.website,
        support_email=m.support_email,
        status=m.status,
        created_at=m.created_at,
    )


def _log(db: Db, action: str, user, m: Merchant, request: Request, **details) -> None:
    audit.record(
        db,
        f"merchant.{action}",
        actor_user_id=user.id,
        target_type="merchant",
        target_id=m.public_id,
        request=request,
        details=details,
    )


@router.post("", response_model=MerchantOut, status_code=201)
def register(body: MerchantIn, request: Request, db: Db, user: CurrentUser):
    """Opens a business account with its own wallet. Simulated: nothing is verified."""
    m = gateway.register(
        db,
        user,
        name=body.name,
        handle=body.handle,
        category=body.category,
        website=body.website,
        support_email=body.support_email and str(body.support_email),
    )
    _log(db, "register", user, m, request)
    db.commit()
    return _out(db, m)


@router.get("", response_model=MerchantOut)
def profile(db: Db, m: OwnMerchant):
    return _out(db, m)


@router.patch("", response_model=MerchantOut)
def update(body: MerchantPatch, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name"):
        db.get(Account, m.account_id).owner = changes["name"]
    for field in ("website", "support_email"):
        if field in changes:
            setattr(m, field, changes[field] and str(changes[field]))
    _log(db, "update", user, m, request, changed=sorted(changes))
    db.commit()
    return _out(db, m)


# --- keys -------------------------------------------------------------------------


def _key_out(k: ApiKey, secret: str | None = None):
    data = dict(
        id=k.id,
        name=k.name,
        hint=f"{gateway.KEY_PREFIX}…{k.last4}",
        created_at=k.created_at,
        last_used_at=k.last_used_at,
        expires_at=k.expires_at,
        revoked_at=k.revoked_at,
        usable=gateway.usable(k),
    )
    return NewKeyOut(**data, secret=secret) if secret else KeyOut(**data)


def _own_key(db: Db, m: Merchant, key_id: int) -> ApiKey:
    row = db.get(ApiKey, key_id)
    if row is None or row.merchant_id != m.id:
        raise HTTPException(404, "Key not found.")
    return row


@router.get("/keys", response_model=list[KeyOut])
def list_keys(db: Db, m: OwnMerchant):
    rows = db.scalars(select(ApiKey).where(ApiKey.merchant_id == m.id).order_by(ApiKey.id.desc()))
    return [_key_out(k) for k in rows]


@router.post("/keys", response_model=NewKeyOut, status_code=201)
def create_key(body: KeyIn, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    """Makes a test key. It is in this response only: PayStream keeps just a hash."""
    enforce("webhook_config", m.id)
    row, secret = gateway.create_key(db, m, body.name)
    _log(db, "key_create", user, m, request, key_id=row.id)
    db.commit()
    return _key_out(row, secret)


@router.post("/keys/{key_id}/rotate", response_model=NewKeyOut, status_code=201)
def rotate_key(key_id: int, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    """Makes a replacement. The old key keeps working for 24 hours."""
    enforce("webhook_config", m.id)
    row, secret = gateway.rotate_key(db, m, _own_key(db, m, key_id))
    _log(db, "key_rotate", user, m, request, key_id=key_id, new_key_id=row.id)
    db.commit()
    return _key_out(row, secret)


@router.delete("/keys/{key_id}", status_code=204)
def revoke_key(key_id: int, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    row = _own_key(db, m, key_id)
    row.revoked_at = row.revoked_at or utcnow()
    _log(db, "key_revoke", user, m, request, key_id=key_id)
    db.commit()


# --- payment links -------------------------------------------------------------------


def _link_out(db: Db, link: PaymentLink) -> LinkOut:
    paid = db.scalar(
        select(func.count())
        .select_from(PaymentIntent)
        .where(
            PaymentIntent.payment_link_id == link.id,
            PaymentIntent.status.in_([IntentStatus.SUCCEEDED, IntentStatus.REFUNDED]),
        )
    )
    return LinkOut(
        id=link.public_id,
        title=link.title,
        amount_cents=link.amount_cents,
        active=link.active,
        url=gateway.link_url(link),
        paid_count=paid,
        created_at=link.created_at,
    )


@router.get("/links", response_model=list[LinkOut])
def list_links(db: Db, m: OwnMerchant):
    rows = db.scalars(
        select(PaymentLink)
        .where(PaymentLink.merchant_id == m.id)
        .order_by(PaymentLink.id.desc())
        .limit(100)
    ).all()
    return [_link_out(db, link) for link in rows]


@router.post("/links", response_model=LinkOut, status_code=201)
def create_link(body: LinkIn, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    enforce("webhook_config", m.id)
    link = PaymentLink(
        public_id=gateway.new_id("plink"),
        merchant_id=m.id,
        title=body.title,
        amount_cents=body.amount_cents,
    )
    db.add(link)
    _log(db, "link_create", user, m, request, amount_cents=body.amount_cents)
    db.commit()
    return _link_out(db, link)


@router.patch("/links/{link_id}", response_model=LinkOut)
def update_link(link_id: str, body: LinkPatch, db: Db, m: OwnMerchant):
    link = db.scalar(select(PaymentLink).where(PaymentLink.public_id == link_id))
    if link is None or link.merchant_id != m.id:
        raise HTTPException(404, "Payment link not found.")
    link.active = body.active
    db.commit()
    return _link_out(db, link)


# --- payments, figures, settlements ----------------------------------------------------


@router.get("/payments", response_model=MerchantPaymentPage)
def payments(
    db: Db,
    m: OwnMerchant,
    f: Filter,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Money customers sent the business, through checkout or straight to its handle."""
    f.direction = "in"
    found = history.page(db, m.account_id, f, page, page_size)
    intents = {
        i.transaction_id: i
        for i in db.scalars(
            select(PaymentIntent).where(
                PaymentIntent.transaction_id.in_([t.id for t in found.items])
            )
        )
    }
    return MerchantPaymentPage(
        items=[
            MerchantPaymentOut(
                transaction=t,
                payment_intent=intents[t.id].public_id if t.id in intents else None,
                order_ref=intents[t.id].order_ref if t.id in intents else None,
            )
            for t in found.items
        ],
        total=found.total,
        page=found.page,
        page_size=found.page_size,
    )


@router.get("/intents", response_model=IntentPage)
def intents(
    db: Db, m: OwnMerchant, before: str | None = None, limit: int = Query(20, ge=1, le=100)
):
    from app.api.gateway import intent_page

    return intent_page(db, m, before, limit)


@router.get("/figures", response_model=FiguresOut)
def figures(db: Db, m: OwnMerchant, days: Annotated[int, Query(ge=7, le=90)] = 30):
    return gateway.figures(db, m, days)


@router.post("/payments/{txn_id}/refund", response_model=TxnView)
def refund(
    txn_id: int, body: RefundIn, request: Request, db: Db, user: CurrentUser, m: OwnMerchant
):
    """Gives a customer their money back, in full. Needs your PIN."""
    enforce("refund", user.id)
    txn = db.get(Transaction, txn_id)
    if txn is None or txn.to_account_id != m.account_id:
        raise HTTPException(404, "Payment not found.")
    _check_pin(db, user, body.pin, request, "refund")
    txn = refunds.request(db, txn_id, m.account_id, user.id)
    _log(db, "refund", user, m, request, transaction_id=txn_id, status=txn.status)
    db.commit()
    return history.get_view(db, txn_id, m.account_id)


@router.get("/settlements", response_model=TxnPage)
def settlements(db: Db, m: OwnMerchant, page: Annotated[int, Query(ge=1)] = 1):
    return history.page(db, m.account_id, HistoryFilter(direction="out", kind="PAYOUT"), page, 20)


@router.post("/settlements", response_model=TxnView, status_code=201)
def settle(
    body: SettleIn,
    request: Request,
    response: Response,
    idempotency_key: Key,
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
    m: OwnMerchant,
):
    """Moves money from the business wallet to your own. Needs your PIN."""
    enforce("payment", user.id)
    _check_pin(db, user, body.pin, request, "settlement")
    try:
        txn, replayed = gateway.settle_to_owner(db, m, wallet, idempotency_key, body.amount_cents)
    except HTTPException as exc:
        if exc.detail == "insufficient funds":
            raise HTTPException(422, "The business balance is too low for this.") from exc
        raise
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        _log(db, "settlement", user, m, request, amount_cents=body.amount_cents)
        db.commit()
    return history.get_view(db, txn.id, m.account_id)


# --- webhooks -------------------------------------------------------------------------


def _endpoint_out(e: WebhookEndpoint) -> EndpointOut:
    return EndpointOut(
        id=e.public_id,
        url=e.url,
        events=e.events.split(","),
        active=e.active,
        created_at=e.created_at,
    )


def _own_endpoint(db: Db, m: Merchant, public_id: str) -> WebhookEndpoint:
    e = db.scalar(select(WebhookEndpoint).where(WebhookEndpoint.public_id == public_id))
    if e is None or e.merchant_id != m.id or e.deleted_at is not None:
        raise HTTPException(404, "Webhook endpoint not found.")
    return e


@router.get("/webhooks", response_model=list[EndpointOut])
def list_endpoints(db: Db, m: OwnMerchant):
    return [_endpoint_out(e) for e in webhooks.endpoints_of(db, m.id)]


@router.post("/webhooks", response_model=EndpointOut, status_code=201)
def add_endpoint(body: EndpointIn, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    enforce("webhook_config", m.id)
    if len(webhooks.endpoints_of(db, m.id)) >= MAX_ENDPOINTS:
        raise HTTPException(409, f"You can have {MAX_ENDPOINTS} endpoints. Remove one first.")
    db.commit()  # the name lookup below can be slow: hold no database transaction
    try:
        webhooks.check_url(body.url)
    except webhooks.UnsafeUrl as exc:
        raise HTTPException(422, str(exc)) from exc
    e = WebhookEndpoint(
        public_id=gateway.new_id("we"),
        merchant_id=m.id,
        url=body.url,
        events=",".join(sorted(set(body.events))),
        secret_salt=webhooks.new_salt(),
    )
    db.add(e)
    _log(db, "webhook_add", user, m, request, endpoint=e.public_id)
    db.commit()
    return _endpoint_out(e)


@router.patch("/webhooks/{endpoint_id}", response_model=EndpointOut)
def update_endpoint(endpoint_id: str, body: EndpointPatch, db: Db, m: OwnMerchant):
    e = _own_endpoint(db, m, endpoint_id)
    if body.active is not None:
        e.active = body.active
    if body.events:
        e.events = ",".join(sorted(set(body.events)))
    db.commit()
    return _endpoint_out(e)


@router.delete("/webhooks/{endpoint_id}", status_code=204)
def remove_endpoint(endpoint_id: str, request: Request, db: Db, user: CurrentUser, m: OwnMerchant):
    e = _own_endpoint(db, m, endpoint_id)
    e.deleted_at, e.active = utcnow(), False
    _log(db, "webhook_remove", user, m, request, endpoint=endpoint_id)
    db.commit()


@router.post("/webhooks/{endpoint_id}/secret", response_model=SecretOut)
def reveal_secret(
    endpoint_id: str,
    request: Request,
    db: Db,
    user: CurrentUser,
    m: OwnMerchant,
    roll: bool = False,
):
    """Shows the signing secret. With roll=true, replaces it first: the old one stops
    working at once."""
    e = _own_endpoint(db, m, endpoint_id)
    if roll:
        e.secret_salt = webhooks.new_salt()
    action = "webhook_signing_roll" if roll else "webhook_signing_view"
    _log(db, action, user, m, request, endpoint=endpoint_id)
    db.commit()
    return SecretOut(id=e.public_id, secret=webhooks.secret_for(e))


@router.post("/webhooks/{endpoint_id}/test", response_model=EventOut, status_code=202)
def send_test(endpoint_id: str, db: Db, m: OwnMerchant):
    """Queues a webhook.test event to this endpoint."""
    enforce("webhook_config", m.id)
    e = _own_endpoint(db, m, endpoint_id)
    if not e.active:
        raise HTTPException(409, "Turn this endpoint on first.")
    source = gateway.new_id("test")
    data = {"message": "A test event from PayStream."}
    event = webhooks.record_event(db, m, webhooks.TEST, data, source, only=e)
    db.commit()
    return _event_out(db, event)


def _event_out(db: Db, event: WebhookEvent) -> EventOut:
    rows = db.execute(
        select(WebhookDelivery, WebhookEndpoint)
        .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
        .where(WebhookDelivery.event_id == event.id)
        .order_by(WebhookDelivery.id)
    ).all()
    deliveries = []
    for d, e in rows:
        tries = db.scalars(
            select(WebhookAttempt)
            .where(WebhookAttempt.delivery_id == d.id)
            .order_by(WebhookAttempt.id.desc())
            .limit(10)
        ).all()
        deliveries.append(
            DeliveryOut(
                id=d.id,
                endpoint_id=e.public_id,
                url=e.url,
                status=d.status,
                attempts=d.attempts,
                next_attempt_at=d.next_attempt_at,
                delivered_at=d.delivered_at,
                log=[AttemptOut.model_validate(t, from_attributes=True) for t in tries],
            )
        )
    return EventOut(
        id=event.public_id,
        type=event.type,
        created_at=event.created_at,
        payload=json.loads(event.payload),
        deliveries=deliveries,
    )


@router.get("/events", response_model=list[EventOut])
def list_events(db: Db, m: OwnMerchant, limit: Annotated[int, Query(ge=1, le=100)] = 25):
    rows = db.scalars(
        select(WebhookEvent)
        .where(WebhookEvent.merchant_id == m.id)
        .order_by(WebhookEvent.id.desc())
        .limit(limit)
    ).all()
    return [_event_out(db, e) for e in rows]


@router.post("/deliveries/{delivery_id}/resend", response_model=EventOut, status_code=202)
def resend(delivery_id: int, db: Db, m: OwnMerchant):
    enforce("webhook_config", m.id)
    d = db.get(WebhookDelivery, delivery_id)
    event = db.get(WebhookEvent, d.event_id) if d else None
    if event is None or event.merchant_id != m.id:
        raise HTTPException(404, "Delivery not found.")
    endpoint = db.get(WebhookEndpoint, d.endpoint_id)
    if endpoint.deleted_at is not None or not endpoint.active:
        raise HTTPException(409, "That endpoint is turned off or removed.")
    webhooks.resend(db, d)
    return _event_out(db, event)


@router.get("/api-errors", response_model=list[ApiErrorOut])
def api_errors(db: Db, m: OwnMerchant):
    """Your latest failed API calls. Kept for 30 days, without bodies or keys."""
    rows = db.scalars(
        select(ApiErrorLog)
        .where(ApiErrorLog.merchant_id == m.id)
        .order_by(ApiErrorLog.id.desc())
        .limit(50)
    ).all()
    return [ApiErrorOut.model_validate(r, from_attributes=True) for r in rows]
