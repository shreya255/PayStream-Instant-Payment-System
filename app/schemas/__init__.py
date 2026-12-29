import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

# ---------------------------------------------------------------------------
# Original 0.1 API (still served at /transfers, /accounts, /fraud/flagged)
# ---------------------------------------------------------------------------


class TransferRequest(BaseModel):
    from_account_id: int
    to_account_id: int
    amount_cents: int = Field(gt=0, lt=10**15)

    @model_validator(mode="after")
    def _distinct_accounts(self):
        if self.from_account_id == self.to_account_id:
            raise ValueError("from_account_id and to_account_id must differ")
        return self


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    idempotency_key: str
    from_account_id: int
    to_account_id: int
    amount_cents: int
    status: str
    attempts: int
    fraud_flagged: bool
    fraud_reasons: str | None
    created_at: datetime


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner: str
    balance_cents: int


# ---------------------------------------------------------------------------
# Shared field types
# ---------------------------------------------------------------------------

HANDLE_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{1,30})[a-z0-9]$")
RESERVED_HANDLES = {"admin", "paystream", "support", "system", "reserve", "help", "security"}


def _handle(value: str) -> str:
    value = value.strip().lower().removeprefix("@")
    if not HANDLE_RE.fullmatch(value):
        raise ValueError(
            "use 3 to 32 lowercase letters, numbers, dots, dashes or underscores, "
            "starting and ending with a letter or number"
        )
    return value


def _new_handle(value: str) -> str:
    value = _handle(value)
    if value in RESERVED_HANDLES:
        raise ValueError("this handle is reserved")
    return value


def _one_line(value: str) -> str:
    value = " ".join(value.split())
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("must not contain control characters")
    return value


Handle = Annotated[str, AfterValidator(_handle)]
NewHandle = Annotated[str, AfterValidator(_new_handle)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=100), AfterValidator(_one_line)]
Note = Annotated[str, StringConstraints(max_length=140), AfterValidator(_one_line)]
Nickname = Annotated[str, StringConstraints(min_length=1, max_length=60), AfterValidator(_one_line)]
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]
Pin = Annotated[str, StringConstraints(pattern=r"^\d{4,6}$")]
Cents = Annotated[int, Field(gt=0, lt=10**12)]
Theme = Literal["light", "dark", "system"]
# The database stores naive UTC. Marked as UTC on the way out ("...Z"), so clients don't
# read it as local time.
UtcDatetime = Annotated[datetime, AfterValidator(lambda d: d.replace(tzinfo=d.tzinfo or UTC))]


def as_utc(d: datetime | None) -> datetime | None:
    """The database keeps UTC without a zone. Endpoints that return plain dicts pass
    times through this, so the JSON says "+00:00" and browsers don't read local time."""
    return None if d is None else d.replace(tzinfo=d.tzinfo or UTC)


# ---------------------------------------------------------------------------
# Sign-in and profile
# ---------------------------------------------------------------------------


class RegisterIn(BaseModel):
    email: EmailStr
    full_name: Name
    password: Password
    handle: NewHandle | None = None


class LoginIn(BaseModel):
    email: EmailStr
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class MeOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    handle: str
    account_id: int
    has_pin: bool
    theme: str
    notify_payments: bool
    notify_security: bool
    notify_product: bool
    created_at: UtcDatetime


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: MeOut


class ProfileIn(BaseModel):
    full_name: Name | None = None
    theme: Theme | None = None
    notify_payments: bool | None = None
    notify_security: bool | None = None
    notify_product: bool | None = None


class PasswordChangeIn(BaseModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    new_password: Password


class PinSetIn(BaseModel):
    pin: Pin
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


# ---------------------------------------------------------------------------
# Wallet and payments
# ---------------------------------------------------------------------------


class Party(BaseModel):
    name: str
    handle: str | None


class WalletOut(BaseModel):
    account_id: int
    handle: str
    display_name: str
    balance_cents: int
    held_cents: int


class MonthPoint(BaseModel):
    month: str  # YYYY-MM
    money_in_cents: int
    money_out_cents: int


class DayPoint(BaseModel):
    date: str  # YYYY-MM-DD
    spent_cents: int


class TxnView(BaseModel):
    id: int
    reference: str
    kind: str
    status: str
    direction: Literal["in", "out"]
    amount_cents: int
    description: str | None
    counterparty: Party
    sender: Party
    recipient: Party
    attempts: int
    created_at: UtcDatetime
    updated_at: UtcDatetime | None = None
    failure_reason: str | None = None
    # True when the viewer received this payment and can still refund it.
    can_refund: bool = False
    # Only filled in for admins.
    fraud_flagged: bool | None = None
    fraud_reasons: str | None = None
    needs_review: bool | None = None
    reconcile_attempts: int | None = None
    next_check_at: UtcDatetime | None = None
    # The fraud check: for the payer and staff only. The score is for staff only.
    risk_band: str | None = None
    risk_action: str | None = None
    hold_until: UtcDatetime | None = None
    risk_score: int | None = None


class SummaryOut(BaseModel):
    balance_cents: int
    held_cents: int
    received_cents: int
    sent_cents: int
    topped_up_cents: int
    month_spent_cents: int
    completed_count: int
    failed_count: int
    in_progress_count: int
    months: list[MonthPoint]
    days: list[DayPoint]
    recent: list[TxnView]


class TopUpIn(BaseModel):
    amount_cents: Cents


class RecipientOut(BaseModel):
    handle: str
    display_name: str
    kind: str
    is_self: bool


class PaymentIn(BaseModel):
    to_handle: Handle
    amount_cents: Cents
    description: Note | None = None
    pin: Pin


class TxnPage(BaseModel):
    items: list[TxnView]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Saved payees
# ---------------------------------------------------------------------------


class BeneficiaryIn(BaseModel):
    handle: Handle
    nickname: Nickname | None = None


class BeneficiaryPatch(BaseModel):
    nickname: Nickname


class BeneficiaryOut(BaseModel):
    id: int
    handle: str
    display_name: str
    nickname: str
    created_at: UtcDatetime
    last_used_at: UtcDatetime | None


class RecentPayeeOut(BaseModel):
    handle: str
    display_name: str
    last_paid_at: UtcDatetime


# ---------------------------------------------------------------------------
# Payment history, refunds and notifications
# ---------------------------------------------------------------------------


class TimelineEntry(BaseModel):
    status: str
    previous_status: str | None
    reason: str | None
    actor: str  # "PayStream", "You", "Support"; admins see the raw actor
    at: UtcDatetime


class RefundIn(BaseModel):
    pin: Pin


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    transaction_id: int | None
    created_at: UtcDatetime
    read: bool


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    unread: int
    # Pass as before_id to get the next (older) page; null at the end.
    next_before_id: int | None


class UnreadOut(BaseModel):
    unread: int


class ReadIn(BaseModel):
    read: bool = True


class WsTicketOut(BaseModel):
    ticket: str
    expires_in: int


# ---------------------------------------------------------------------------
# Administration
# ---------------------------------------------------------------------------


class ResolveIn(BaseModel):
    outcome: Literal["COMPLETED", "FAILED"]
    note: Annotated[
        str, StringConstraints(min_length=10, max_length=200), AfterValidator(_one_line)
    ]


class CheckOut(BaseModel):
    transaction_id: int
    reference: str | None = None
    attempt: int
    bank_status: str
    outcome: str
    actor: str
    note: str | None
    next_attempt_at: UtcDatetime | None
    created_at: UtcDatetime


class EntryOut(BaseModel):
    account: str
    account_name: str
    side: Literal["debit", "credit"]
    amount_cents: int


class JournalOut(BaseModel):
    reference: str
    kind: str
    created_at: UtcDatetime
    reverses: str | None
    entries: list[EntryOut]


class BankRecordOut(BaseModel):
    scenario: str
    booked: bool
    first_contact_at: UtcDatetime
    settles_at: UtcDatetime | None


class AdminTxnDetail(BaseModel):
    transaction: TxnView
    timeline: list[TimelineEntry]
    journals: list[JournalOut]
    checks: list[CheckOut]
    bank: BankRecordOut | None


class ReconciliationOut(BaseModel):
    counts: dict[str, int]
    held: list[TxnView]
    recent_checks: list[CheckOut]


class ResolveOut(BaseModel):
    transaction: TxnView
    decided_by: Literal["bank", "admin"]


class LedgerReportOut(BaseModel):
    balanced: bool
    journals: int
    total_debits_cents: int
    total_credits_cents: int
    cash_cents: int
    settlement_cents: int
    owed_to_wallets_cents: int
    unbalanced_journals: list[str]
    account_mismatches: list[str]
    wallet_mismatches: list[str]
    hold_mismatches: list[str]


class DeadLetterOut(BaseModel):
    id: int
    consumer: str
    topic: str
    event_id: str | None
    error: str
    attempts: int
    created_at: UtcDatetime
    last_retry_at: UtcDatetime | None
    resolved_at: UtcDatetime | None


class AuditOut(BaseModel):
    id: int
    actor: str | None
    action: str
    outcome: str
    target_type: str | None
    target_id: str | None
    ip: str | None
    request_id: str | None
    details: str | None
    created_at: UtcDatetime


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_before_id: int | None


class SystemOut(BaseModel):
    database: str
    store: str
    event_bus: str
    jobs_in_process: bool
    outbox: dict[str, int]
    dead_letters_open: int
    reconciliation: dict[str, int]
    jobs: dict[str, dict]
