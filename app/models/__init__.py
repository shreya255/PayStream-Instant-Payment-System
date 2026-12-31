from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    Date,
    Float,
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
    # Held by the fraud check before it reaches the bank: waiting for the payer to confirm,
    # for a timed hold to pass, or for a fraud analyst. The money stays reserved.
    ON_HOLD = "ON_HOLD"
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
    PAYOUT = "PAYOUT"  # a merchant's settlement: shop wallet to the owner's wallet


class AccountKind(StrEnum):
    PERSONAL = "PERSONAL"
    MERCHANT = "MERCHANT"
    SYSTEM = "SYSTEM"


class Role(StrEnum):
    USER = "user"
    ADMIN = "admin"
    FRAUD_ANALYST = "fraud_analyst"  # reviews held payments; no other administration


class RiskBand(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RiskAction(StrEnum):
    APPROVE = "approve"  # send it now
    VERIFY = "verify"  # the payer confirms it was them, with their PIN
    HOLD = "hold"  # wait a while; it goes ahead unless an analyst rejects it
    REVIEW = "review"  # an analyst decides; returned to the payer if nobody does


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
    # Set while an administrator has suspended the account: no sign-in, no payments.
    suspended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    suspended_reason: Mapped[str | None] = mapped_column(String(200))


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
    # Added with fraud scoring. Nullable so earlier rows keep working.
    created_at: Mapped[datetime | None] = mapped_column(TIMESTAMP, default=utcnow)
    merchant_category: Mapped[str | None] = mapped_column(String(24))  # see app.ml.features


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_sender_created", "from_account_id", "created_at"),
        Index("ix_transactions_receiver_created", "to_account_id", "created_at"),
        Index("uq_transactions_reference", "reference", unique=True),
        Index("ix_transactions_status_next_check", "status", "next_reconcile_at"),
        Index("ix_transactions_status_hold", "status", "hold_until"),
        Index("ix_transactions_intent", "payment_intent_id"),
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
    # Added with fraud scoring. A hash of the browser and network, never the raw values.
    device_id: Mapped[str | None] = mapped_column(String(64))
    risk_score: Mapped[int | None]
    risk_band: Mapped[str | None] = mapped_column(String(8))
    risk_action: Mapped[str | None] = mapped_column(String(12))
    hold_until: Mapped[datetime | None] = mapped_column(TIMESTAMP)  # while ON_HOLD
    # The merchant payment this pays for. Written with the payment itself, so every later
    # status change can update the payment intent in the same database transaction. No
    # foreign key: payment_intents.transaction_id has one pointing back here.
    payment_intent_id: Mapped[int | None]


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


class RiskAssessment(Base):
    """The fraud check of one payment, as it was made. Never updated."""

    __tablename__ = "risk_assessments"
    __table_args__ = (
        Index("uq_risk_assessments_txn", "transaction_id", unique=True),
        Index("ix_risk_assessments_created", "created_at"),
        CheckConstraint("score >= 0 AND score <= 100", name="ck_risk_assessments_score"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    score: Mapped[int]
    band: Mapped[str] = mapped_column(String(8))
    action: Mapped[str] = mapped_column(String(12))
    mode: Mapped[str] = mapped_column(String(12))  # hybrid, or rules_only without a model
    model_version: Mapped[str | None] = mapped_column(String(40))
    probability: Mapped[float | None] = mapped_column(Float)  # calibrated, synthetic data
    anomaly_percentile: Mapped[float | None] = mapped_column(Float)  # a rank, not a probability
    rule_hits: Mapped[str | None] = mapped_column(String(100))
    reasons: Mapped[str] = mapped_column(Text)  # JSON: [{feature, text, impact, source}]
    features: Mapped[str] = mapped_column(Text)  # JSON: the inputs the model saw
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class FraudReview(Base):
    """Investigation history of a held payment: every hold and decision. Append-only."""

    __tablename__ = "fraud_reviews"
    __table_args__ = (Index("ix_fraud_reviews_txn", "transaction_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    # HELD, CONFIRMED_BY_PAYER, CANCELLED_BY_PAYER, APPROVED, REJECTED, HOLD_ELAPSED, EXPIRED
    decision: Mapped[str] = mapped_column(String(24))
    actor: Mapped[str] = mapped_column(String(40))  # risk, user:7, analyst:9, system
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class Category(Base):
    """A spending category a user added. Built-in ones are in app.services.insights."""

    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_categories_name"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class CategoryRule(Base):
    """File every payment between this user and this payee under one category."""

    __tablename__ = "category_rules"
    __table_args__ = (UniqueConstraint("user_id", "account_id", name="uq_category_rules_payee"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    category: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class TransactionCategory(Base):
    """One user's own category for one payment. The other party never sees it."""

    __tablename__ = "transaction_categories"
    __table_args__ = (
        UniqueConstraint("user_id", "transaction_id", name="uq_transaction_categories"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    category: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class Budget(Base):
    """A monthly spending limit, for one category or (category "*") for everything."""

    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("user_id", "category", name="uq_budgets_category"),
        CheckConstraint("amount_cents > 0", name="ck_budgets_amount"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    category: Mapped[str] = mapped_column(String(32))
    amount_cents: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class SavingsGoal(Base):
    """A target to save by a date. Progress is worked out from payments; no money moves."""

    __tablename__ = "savings_goals"
    __table_args__ = (
        CheckConstraint("target_cents > 0", name="ck_savings_goals_target"),
        Index("ix_savings_goals_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(40))
    target_cents: Mapped[int]
    target_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class ChatConversation(Base):
    """A conversation with the assistant. Only its owner can read it."""

    __tablename__ = "chat_conversations"
    __table_args__ = (Index("ix_chat_conversations_user", "user_id", "updated_at"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_conversation", "conversation_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("chat_conversations.id"))
    role: Mapped[str] = mapped_column(String(12))  # user or assistant
    content: Mapped[str] = mapped_column(Text)
    cards: Mapped[str | None] = mapped_column(Text)  # JSON: data cards built from tool results
    meta: Mapped[str | None] = mapped_column(Text)  # JSON: intent, tools, model, checks
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


# --- merchants ------------------------------------------------------------------


class MerchantStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class IntentStatus(StrEnum):
    """What a merchant sees. Follows the paying transaction; see app.services.gateway."""

    REQUIRES_PAYMENT = "requires_payment"  # nobody has paid, or the last try failed
    PROCESSING = "processing"  # a payment is in flight, held or waiting on the bank
    SUCCEEDED = "succeeded"
    REFUNDED = "refunded"
    CANCELED = "canceled"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # gave up after the last retry


class Merchant(Base):
    """A business that takes simulated payments. It has its own wallet, apart from its
    owner's, so sales, refunds and settlements to the owner are ordinary ledger movements."""

    __tablename__ = "merchants"
    __table_args__ = (
        Index("uq_merchants_user", "user_id", unique=True),
        Index("uq_merchants_account", "account_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(40), unique=True)  # mer_...
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    website: Mapped[str | None] = mapped_column(String(200))
    support_email: Mapped[str | None] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(String(16), default=MerchantStatus.ACTIVE)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class ApiKey(Base):
    """A merchant's secret test key. Only a SHA-256 of it is stored: the key is 256 random
    bits, so there is nothing to guess and a slow hash would add nothing."""

    __tablename__ = "api_keys"
    __table_args__ = (Index("ix_api_keys_merchant", "merchant_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    name: Mapped[str] = mapped_column(String(60))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    last4: Mapped[str] = mapped_column(String(4))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    # A rotated key keeps working until then, so a shop can switch without downtime.
    expires_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class PaymentLink(Base):
    """A reusable link that asks for a fixed amount."""

    __tablename__ = "payment_links"
    __table_args__ = (
        Index("ix_payment_links_merchant", "merchant_id", "id"),
        CheckConstraint("amount_cents > 0", name="ck_payment_links_amount"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(40), unique=True)  # plink_...
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    title: Mapped[str] = mapped_column(String(100))
    amount_cents: Mapped[int]
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class PaymentIntent(Base):
    """One amount a merchant wants to collect, paid at most once."""

    __tablename__ = "payment_intents"
    __table_args__ = (
        Index("ix_payment_intents_merchant", "merchant_id", "id"),
        UniqueConstraint("merchant_id", "idempotency_key", name="uq_payment_intents_key"),
        CheckConstraint("amount_cents > 0", name="ck_payment_intents_amount"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(40), unique=True)  # pi_test_...
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    payment_link_id: Mapped[int | None] = mapped_column(ForeignKey("payment_links.id"))
    amount_cents: Mapped[int]
    description: Mapped[str | None] = mapped_column(String(140))
    order_ref: Mapped[str | None] = mapped_column(String(100))  # the shop's own order number
    status: Mapped[str] = mapped_column(String(20), default=IntentStatus.REQUIRES_PAYMENT)
    # The Idempotency-Key the shop created it with, so a retry returns the same intent.
    idempotency_key: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0)
    transaction_id: Mapped[int | None] = mapped_column(  # the latest payment made for it
        ForeignKey("transactions.id")
    )
    last_error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    succeeded_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class CheckoutSession(Base):
    """A page on PayStream where a customer pays one intent. Expires."""

    __tablename__ = "checkout_sessions"
    __table_args__ = (Index("ix_checkout_sessions_intent", "payment_intent_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(60), unique=True)  # cs_test_...
    payment_intent_id: Mapped[int] = mapped_column(ForeignKey("payment_intents.id"))
    success_url: Mapped[str | None] = mapped_column(String(500))
    cancel_url: Mapped[str | None] = mapped_column(String(500))
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class WebhookEndpoint(Base):
    """Where a merchant wants events sent. The signing secret is not stored: it is derived
    from WEBHOOK_SIGNING_KEY and this salt, so a copy of the database reveals no secret."""

    __tablename__ = "webhook_endpoints"
    __table_args__ = (Index("ix_webhook_endpoints_merchant", "merchant_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(40), unique=True)  # we_...
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    url: Mapped[str] = mapped_column(String(500))
    events: Mapped[str] = mapped_column(String(200))  # comma-separated types
    secret_salt: Mapped[str] = mapped_column(String(32))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class WebhookEvent(Base):
    """Something that happened to a merchant's payment, exactly as it is sent."""

    __tablename__ = "webhook_events"
    __table_args__ = (Index("ix_webhook_events_merchant", "merchant_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(40), unique=True)  # evt_...
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[str] = mapped_column(Text)
    # The PayStream event it came from. Unique, so a redelivery cannot make a second one.
    source_event_id: Mapped[str] = mapped_column(String(60), unique=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class WebhookDelivery(Base):
    """One event on its way to one endpoint."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("event_id", "endpoint_id", name="uq_webhook_deliveries"),
        Index("ix_webhook_deliveries_due", "status", "next_attempt_at"),
        Index("ix_webhook_deliveries_endpoint", "endpoint_id", "id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("webhook_events.id"))
    endpoint_id: Mapped[int] = mapped_column(ForeignKey("webhook_endpoints.id"))
    status: Mapped[str] = mapped_column(String(12), default=DeliveryStatus.PENDING)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(TIMESTAMP, default=utcnow)
    claimed_until: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)


class WebhookAttempt(Base):
    """Each try at a delivery and what came back. Response bodies are never stored."""

    __tablename__ = "webhook_attempts"
    __table_args__ = (Index("ix_webhook_attempts_delivery", "delivery_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("webhook_deliveries.id"))
    attempt: Mapped[int]
    response_status: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(String(200))
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


class ApiErrorLog(Base):
    """Failed merchant API calls, shown to the merchant. No bodies, headers or keys."""

    __tablename__ = "api_error_logs"
    __table_args__ = (Index("ix_api_error_logs_merchant", "merchant_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(200))
    status: Mapped[int]
    message: Mapped[str] = mapped_column(String(300))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)


# Ledger rows are never updated or deleted, and every wallet gets its ledger accounts
# (see app.models.hooks).
from app.models import hooks  # noqa: E402,F401
