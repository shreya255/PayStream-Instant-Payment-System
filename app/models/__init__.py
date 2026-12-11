from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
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
    FAILED = "FAILED"
    REVERSED = "REVERSED"


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("balance_cents >= 0", name="ck_accounts_balance"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100))
    balance_cents: Mapped[int]


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (Index("ix_transactions_sender_created", "from_account_id", "created_at"),)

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
