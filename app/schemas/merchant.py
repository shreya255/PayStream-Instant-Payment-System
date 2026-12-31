"""Requests and responses for merchants, checkout and the merchant API."""

from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints, field_validator

from app.ml.features import PAYEE_CATEGORIES
from app.schemas import Cents, Name, NewHandle, Note, Pin, TxnView, UtcDatetime
from app.services.webhooks import EVENT_TYPES


def _web_url(value: str) -> str:
    """An address a customer's browser may be sent to: http(s) only, never javascript:."""
    parts = urlsplit(value)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValueError("use a full https:// address")
    if parts.username is not None or any(ord(c) <= 32 for c in value) or "\\" in value:
        raise ValueError("this address is not valid")
    return value


WebUrl = Annotated[str, StringConstraints(max_length=500), AfterValidator(_web_url)]
Site = Annotated[str, StringConstraints(max_length=200), AfterValidator(_web_url)]
OrderRef = Annotated[str, StringConstraints(max_length=100, pattern=r"^[\w .:#/-]+$")]


class MerchantIn(BaseModel):
    name: Name
    handle: NewHandle
    category: str = "shopping"
    website: Site | None = None
    support_email: EmailStr | None = None

    @field_validator("category")
    @classmethod
    def _category(cls, value: str) -> str:
        if value not in PAYEE_CATEGORIES or value == "person":
            raise ValueError("choose one of the business categories")
        return value


class MerchantPatch(BaseModel):
    name: Name | None = None
    website: Site | None = None
    support_email: EmailStr | None = None


class MerchantOut(BaseModel):
    id: str
    name: str
    handle: str
    category: str
    website: str | None
    support_email: str | None
    status: str
    created_at: UtcDatetime


class KeyIn(BaseModel):
    name: Annotated[Name, Field(max_length=60)]


class KeyOut(BaseModel):
    id: int
    name: str
    hint: str  # sk_test_...a1b2
    created_at: UtcDatetime
    last_used_at: UtcDatetime | None
    expires_at: UtcDatetime | None
    revoked_at: UtcDatetime | None
    usable: bool


class NewKeyOut(KeyOut):
    secret: str  # shown once


class LinkIn(BaseModel):
    title: Name
    amount_cents: Cents


class LinkPatch(BaseModel):
    active: bool


class LinkOut(BaseModel):
    id: str
    title: str
    amount_cents: int
    active: bool
    url: str
    paid_count: int
    created_at: UtcDatetime


class IntentIn(BaseModel):
    amount_cents: Cents
    currency: Literal["USD"] = "USD"
    description: Note | None = None
    order_ref: OrderRef | None = None


class IntentOut(BaseModel):
    id: str
    amount_cents: int
    currency: str = "USD"
    description: str | None
    order_ref: str | None
    status: str
    attempts: int
    last_error: str | None
    reference: str | None
    livemode: bool = False
    created_at: UtcDatetime
    succeeded_at: UtcDatetime | None


class IntentPage(BaseModel):
    items: list[IntentOut]
    next_before: str | None


class SessionIn(BaseModel):
    """Either an existing payment_intent, or an amount to make one from."""

    payment_intent: str | None = None
    amount_cents: Cents | None = None
    description: Note | None = None
    order_ref: OrderRef | None = None
    success_url: WebUrl | None = None
    cancel_url: WebUrl | None = None


class SessionOut(BaseModel):
    id: str
    url: str
    payment_intent: str
    status: Literal["open", "complete", "expired"]
    expires_at: UtcDatetime
    livemode: bool = False


class ApiRefundIn(BaseModel):
    payment_intent: str


class ApiRefundOut(BaseModel):
    payment_intent: str
    amount_cents: int
    status: str


class CheckoutOut(BaseModel):
    """What a customer sees. Holds nothing about anyone who tried to pay before."""

    id: str
    merchant_name: str
    merchant_handle: str
    merchant_website: str | None
    support_email: str | None
    amount_cents: int
    description: str | None
    status: str
    expired: bool
    available: bool
    expires_at: UtcDatetime
    last_error: str | None
    # Only while there is a reason to leave: after paying, or to go back.
    success_url: str | None
    cancel_url: str | None


class PublicLinkOut(BaseModel):
    id: str
    title: str
    amount_cents: int
    merchant_name: str
    merchant_handle: str
    available: bool


class StartOut(BaseModel):
    checkout_id: str


class PayIn(BaseModel):
    pin: Pin


class MerchantPaymentOut(BaseModel):
    transaction: TxnView
    payment_intent: str | None
    order_ref: str | None


class MerchantPaymentPage(BaseModel):
    items: list[MerchantPaymentOut]
    total: int
    page: int
    page_size: int


class SettleIn(BaseModel):
    amount_cents: Cents
    pin: Pin


class DayCents(BaseModel):
    date: date
    cents: int


class FiguresOut(BaseModel):
    days: int
    available_cents: int
    held_cents: int
    settled_cents: int
    gross_cents: int
    refunded_cents: int
    net_cents: int
    sales: int
    failed: int
    pending: int
    average_cents: int | None
    daily: list[DayCents]
    checkouts: dict[str, int]


EventType = Literal["payment.completed", "payment.failed", "payment.refunded", "fraud.detected"]
assert set(EventType.__args__) == set(EVENT_TYPES)


class EndpointIn(BaseModel):
    url: Annotated[str, StringConstraints(min_length=8, max_length=500)]
    events: Annotated[list[EventType], Field(min_length=1)]


class EndpointPatch(BaseModel):
    active: bool | None = None
    events: Annotated[list[EventType], Field(min_length=1)] | None = None


class EndpointOut(BaseModel):
    id: str
    url: str
    events: list[str]
    active: bool
    created_at: UtcDatetime


class SecretOut(BaseModel):
    id: str
    secret: str


class AttemptOut(BaseModel):
    attempt: int
    response_status: int | None
    error: str | None
    duration_ms: int
    created_at: UtcDatetime


class DeliveryOut(BaseModel):
    id: int
    endpoint_id: str
    url: str
    status: str
    attempts: int
    next_attempt_at: UtcDatetime | None
    delivered_at: UtcDatetime | None
    log: list[AttemptOut]


class EventOut(BaseModel):
    id: str
    type: str
    created_at: UtcDatetime
    payload: dict
    deliveries: list[DeliveryOut]


class ApiErrorOut(BaseModel):
    id: int
    method: str
    path: str
    status: int
    message: str
    request_id: str | None
    created_at: UtcDatetime
