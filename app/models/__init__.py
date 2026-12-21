from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    # naive UTC so comparisons behave the same on Oracle and SQLite
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Status(StrEnum):
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    # The bank never answered and its records could not be checked: the money stays held
    # until reconciliation learns what the bank did.
    UNKNOWN = "UNKNOWN"
    FAILED = "FAILED"
    REVERSED = "REVERSED"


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
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("balance_cents >= 0", name="ck_accounts_balance"),
        # Unique indexes rather than constraints: they can be added to an existing table on
        # every database, and both Oracle and SQLite allow many NULLs in them.
        Index("uq_accounts_user_id", "user_id", unique=True),
        Index("uq_accounts_handle", "handle", unique=True),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100))
    balance_cents: Mapped[int]
    # Nullable so accounts created before sign-in existed keep working.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    handle: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16), default=AccountKind.PERSONAL)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_sender_created", "from_account_id", "created_at"),
        Index("ix_transactions_receiver_created", "to_account_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    from_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    to_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount_cents: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default=Status.PENDING)
    attempts: Mapped[int] = mapped_column(default=0)
    fraud_flagged: Mapped[bool] = mapped_column(default=False)
    fraud_reasons: Mapped[str | None] = mapped_column(String(200))
    # TIMESTAMP, not DateTime: Oracle maps DateTime to DATE, which drops fractional seconds
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
    description: Mapped[str | None] = mapped_column(String(140))
    kind: Mapped[str] = mapped_column(String(16), default=TxnKind.TRANSFER)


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
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow)
