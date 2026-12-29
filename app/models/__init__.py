from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    # naive UTC so comparisons behave the same on Oracle and SQLite
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Status(StrEnum):
    """Payment states. Allowed changes are in app.services.lifecycle.TRANSITIONS."""

    INITIATED = "INITIATED"  # request received
    VALIDATING = "VALIDATING"  # checking the payer, payee and balance
    PENDING = "PENDING"  # money reserved in the payer's wallet, not yet sent to the bank
    PROCESSING = "PROCESSING"  # handed to the bank at least once
    # The bank never answered and its records could not be checked: the money stays held
    # until reconciliation learns what the bank did.
    UNKNOWN = "UNKNOWN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"  # the bank confirmed it did not move the money
    CANCELLED = "CANCELLED"  # stopped before it reached the bank; the hold is released
    REFUND_PENDING = "REFUND_PENDING"  # refund requested; the refund amount is held
    REFUNDED = "REFUNDED"
    REVERSED = "REVERSED"  # failed, and the hold was given back to the payer


class TxnKind(StrEnum):
    TRANSFER = "TRANSFER"
    TOP_UP = "TOP_UP"  # demo funds from the PayStream demo reserve


class AccountKind(StrEnum):
    PERSONAL = "PERSONAL"
    MERCHANT = "MERCHANT"
    SYSTEM = "SYSTEM"


class Role(StrEnum):
    USER = "user"
    ADMIN = "admin"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default=Role.USER)
    pin_hash: Mapped[str | None] = mapped_column(String(255))
    pin_failed_attempts: Mapped[int] = mapped_column(default=0)
    pin_locked_until: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    login_failed_attempts: Mapped[int] = mapped_column(default=0)
    login_locked_until: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    theme: Mapped[str] = mapped_column(String(8), default="system")
    notify_payments: Mapped[bool] = mapped_column(default=True)
    notify_security: Mapped[bool] = mapped_column(default=True)
    notify_product: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class Account(Base):
    """A wallet. Its balances mirror its two ledger accounts and change only through
    app.services.ledger.post, in the same database transaction as the ledger entries."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("balance_cents >= 0", name="ck_accounts_balance"),
        CheckConstraint("reserved_cents >= 0", name="ck_accounts_reserved"),
        # Unique indexes rather than constraints: they can be added to an existing table on
        # every database, and both Oracle and SQLite allow many NULLs in them.
        Index("uq_accounts_user_id", "user_id", unique=True),
        Index("uq_accounts_handle", "handle", unique=True),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100))
    balance_cents: Mapped[int]  # available to spend
    # Held for payments in flight and refunds in progress. Not spendable.
    reserved_cents: Mapped[int] = mapped_column(default=0, server_default="0")
    # Nullable so accounts created before sign-in existed keep working.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    handle: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16), default=AccountKind.PERSONAL)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_sender_created", "from_account_id", "created_at"),
        Index("ix_transactions_receiver_created", "to_account_id", "created_at"),
        Index("uq_transactions_reference", "reference", unique=True),
        Index("ix_transactions_status_next_check", "status", "next_reconcile_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    from_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    to_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount_cents: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default=Status.INITIATED)
    attempts: Mapped[int] = mapped_column(default=0)  # times handed to the bank
    fraud_flagged: Mapped[bool] = mapped_column(default=False)
    fraud_reasons: Mapped[str | None] = mapped_column(String(200))
    # TIMESTAMP, not DateTime: Oracle maps DateTime to DATE, which drops fractional seconds
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    description: Mapped[str | None] = mapped_column(String(140))
    kind: Mapped[str] = mapped_column(String(16), default=TxnKind.TRANSFER)
    # Added with the ledger. Nullable or defaulted so rows from earlier versions keep working.
    reference: Mapped[str | None] = mapped_column(String(20))  # PS-00000042
    failure_reason: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    # Reconciliation schedule for payments the bank has not answered for.
    reconcile_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_reconcile_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    # Automatic checks gave up; an administrator has to look at it.
    needs_review: Mapped[bool] = mapped_column(default=False, server_default="0")


class TransactionEvent(Base):
    """One row per change of a transaction's status. Append-only."""

    __tablename__ = "transaction_events"
    __table_args__ = (Index("ix_transaction_events_txn", "transaction_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(200))
    actor: Mapped[str] = mapped_column(String(40))  # system, user:7, admin:2, reconciler
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


# --- double-entry ledger ------------------------------------------------------


class LedgerPurpose(StrEnum):
    AVAILABLE = "AVAILABLE"  # a wallet's spendable money
    RESERVED = "RESERVED"  # a wallet's held money
    SETTLEMENT = "SETTLEMENT"  # money passing through the partner bank
    CASH = "CASH"  # the simulated pooled funds that back every wallet


class Side(StrEnum):
    DEBIT = "D"
    CREDIT = "C"


class JournalKind(StrEnum):
    OPENING = "OPENING"  # a wallet's balance when its ledger accounts were opened
    RESERVE = "RESERVE"  # available -> reserved when a payment is accepted
    SETTLE = "SETTLE"  # reserved -> receiver when the payment completes
    RELEASE = "RELEASE"  # reserved -> available when it fails or is cancelled (compensating)
    REFUND_HOLD = "REFUND_HOLD"  # receiver available -> receiver reserved
    REFUND = "REFUND"  # receiver reserved -> payer available (compensating)


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    __table_args__ = (
        CheckConstraint(
            "allow_negative = 1 OR balance_cents >= 0", name="ck_ledger_accounts_balance"
        ),
        CheckConstraint("normal_side IN ('D', 'C')", name="ck_ledger_accounts_side"),
        Index("uq_ledger_accounts_wallet", "wallet_id", "purpose", unique=True),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)  # wallet:12:AVAILABLE
    name: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(16))
    normal_side: Mapped[str] = mapped_column(String(1))
    wallet_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    allow_negative: Mapped[bool] = mapped_column(default=False)
    # Kept in the same database transaction as the entries; verify() recomputes it.
    balance_cents: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class Journal(Base):
    """A balanced set of ledger entries recording one money movement. Immutable."""

    __tablename__ = "journals"
    __table_args__ = (Index("ix_journals_txn", "transaction_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    # PS-00000042:SETTLE. Unique, so the same step can never be posted twice.
    reference: Mapped[str] = mapped_column(String(48), unique=True)
    kind: Mapped[str] = mapped_column(String(16))
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"))
    # A compensating journal points at the one it undoes.
    reverses_journal_id: Mapped[int | None] = mapped_column(ForeignKey("journals.id"))
    description: Mapped[str | None] = mapped_column(String(200))
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_ledger_entries_amount"),
        CheckConstraint("side IN ('D', 'C')", name="ck_ledger_entries_side"),
        Index("ix_ledger_entries_account", "ledger_account_id", "id"),
        Index("ix_ledger_entries_journal", "journal_id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journals.id"))
    ledger_account_id: Mapped[int] = mapped_column(ForeignKey("ledger_accounts.id"))
    side: Mapped[str] = mapped_column(String(1))
    amount_cents: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


# --- reconciliation -------------------------------------------------------------


class ReconciliationAttempt(Base):
    """Each time PayStream asked the bank about a held payment, and what it did next."""

    __tablename__ = "reconciliation_attempts"
    __table_args__ = (Index("ix_reconciliation_attempts_txn", "transaction_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    attempt: Mapped[int]
    bank_status: Mapped[str] = mapped_column(String(16))  # SETTLED, NOT_FOUND, ...
    outcome: Mapped[str] = mapped_column(String(20))  # COMPLETED, REVERSED, STILL_HELD, ...
    actor: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(200))
    next_attempt_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class SimBankPayment(Base):
    """The simulated partner bank's own records. In real life these live at the bank;
    here they are a separate table written in the bank's own database transactions, so
    they survive restarts and reconciliation has something real to compare against."""

    __tablename__ = "sim_bank_payments"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    payment_ref: Mapped[int] = mapped_column(unique=True)  # PayStream's transaction id
    amount_cents: Mapped[int]
    scenario: Mapped[str] = mapped_column(String(16))
    first_contact_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    # False until the bank accepts the payment: a call it never received leaves a row
    # (it saw the attempt) but nothing booked.
    booked: Mapped[bool] = mapped_column(default=False)
    settles_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


# --- events ---------------------------------------------------------------------


class OutboxEvent(Base):
    """Events written in the same database transaction as the change they describe, then
    published by a background job. Publishing can lag or repeat; it never loses one."""

    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_events_pending", "published_at", "dead_at", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    topic: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text)  # the JSON envelope, schema-validated
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    attempts: Mapped[int] = mapped_column(default=0)
    # A publisher leases a batch so two publishers do not send the same events at once.
    claimed_until: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    next_attempt_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    last_error: Mapped[str | None] = mapped_column(String(500))
    dead_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)  # gave up publishing


class ProcessedEvent(Base):
    """Which events each consumer has already handled, so a redelivery does nothing."""

    __tablename__ = "processed_events"
    __table_args__ = (UniqueConstraint("consumer", "event_id", name="uq_processed_events"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    consumer: Mapped[str] = mapped_column(String(64))
    event_id: Mapped[str] = mapped_column(String(36))
    processed_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class DeadLetter(Base):
    """An event a consumer could not handle after its retries, kept for a later retry."""

    __tablename__ = "dead_letters"
    __table_args__ = (Index("ix_dead_letters_open", "resolved_at", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    consumer: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str] = mapped_column(String(64))
    event_id: Mapped[str | None] = mapped_column(String(36))
    payload: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    last_retry_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    resolved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


# --- notifications and audit ---------------------------------------------------


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user", "user_id", "id"),
        Index("ix_notifications_unread", "user_id", "read_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(300))
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"))
    # event:user:kind. Unique, so a redelivered event cannot notify twice.
    dedupe_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    # Email copy, when SMTP is configured: sent time, or tries so far.
    emailed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    email_attempts: Mapped[int] = mapped_column(default=0)


class AuditLog(Base):
    """Who did what to whom. Never holds passwords, PINs, tokens or full card-like data."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_actor", "actor_user_id", "id"),
        Index("ix_audit_logs_action", "action", "id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))  # success, denied, failed
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(45))
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class Beneficiary(Base):
    """A saved payee. Points at the payee's wallet, so a payee never sees who saved them."""

    __tablename__ = "beneficiaries"
    __table_args__ = (UniqueConstraint("user_id", "account_id", name="uq_beneficiaries_payee"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    nickname: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class RefreshToken(Base):
    """One row per issued refresh token. Only a SHA-256 of the token is stored."""

    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Every token rotated from the same login shares a family; reuse of a spent token
    # revokes the whole family.
    family: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP)
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    # Set when spent by a refresh rather than by sign-out (revoked_at is set either way).
    rotated_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


# Ledger rows are never updated or deleted, and every wallet gets its ledger accounts
# (see app.models.hooks).
from app.models import hooks  # noqa: E402,F401
