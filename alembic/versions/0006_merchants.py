"""Merchants: API keys, payment intents, checkout, webhooks. Account suspension.

Additive only: new tables and new nullable columns. Existing users, wallets, payments
and ledger entries are untouched.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer, sa.Identity(), primary_key=True)


def _public(length: int = 40) -> sa.Column:
    return sa.Column("public_id", sa.String(length), nullable=False, unique=True)


def _merchant() -> sa.Column:
    return sa.Column("merchant_id", sa.Integer, sa.ForeignKey("merchants.id"), nullable=False)


def _created() -> sa.Column:
    return sa.Column("created_at", sa.TIMESTAMP, nullable=False)


def upgrade() -> None:
    op.add_column("users", sa.Column("suspended_at", sa.TIMESTAMP))
    op.add_column("users", sa.Column("suspended_reason", sa.String(200)))
    op.add_column("transactions", sa.Column("payment_intent_id", sa.Integer))
    op.create_index("ix_transactions_intent", "transactions", ["payment_intent_id"])

    op.create_table(
        "merchants",
        _id(),
        _public(),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("website", sa.String(200)),
        sa.Column("support_email", sa.String(254)),
        sa.Column("status", sa.String(16), nullable=False),
        _created(),
    )
    op.create_index("uq_merchants_user", "merchants", ["user_id"], unique=True)
    op.create_index("uq_merchants_account", "merchants", ["account_id"], unique=True)

    op.create_table(
        "api_keys",
        _id(),
        _merchant(),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("last4", sa.String(4), nullable=False),
        _created(),
        sa.Column("last_used_at", sa.TIMESTAMP),
        sa.Column("expires_at", sa.TIMESTAMP),
        sa.Column("revoked_at", sa.TIMESTAMP),
    )
    op.create_index("ix_api_keys_merchant", "api_keys", ["merchant_id"])

    op.create_table(
        "payment_links",
        _id(),
        _public(),
        _merchant(),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        _created(),
        sa.CheckConstraint("amount_cents > 0", name="ck_payment_links_amount"),
    )
    op.create_index("ix_payment_links_merchant", "payment_links", ["merchant_id", "id"])

    op.create_table(
        "payment_intents",
        _id(),
        _public(),
        _merchant(),
        sa.Column("payment_link_id", sa.Integer, sa.ForeignKey("payment_links.id")),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("description", sa.String(140)),
        sa.Column("order_ref", sa.String(100)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id")),
        sa.Column("last_error", sa.String(200)),
        _created(),
        sa.Column("updated_at", sa.TIMESTAMP, nullable=False),
        sa.Column("succeeded_at", sa.TIMESTAMP),
        sa.UniqueConstraint("merchant_id", "idempotency_key", name="uq_payment_intents_key"),
        sa.CheckConstraint("amount_cents > 0", name="ck_payment_intents_amount"),
    )
    op.create_index("ix_payment_intents_merchant", "payment_intents", ["merchant_id", "id"])

    op.create_table(
        "checkout_sessions",
        _id(),
        _public(60),
        sa.Column(
            "payment_intent_id", sa.Integer, sa.ForeignKey("payment_intents.id"), nullable=False
        ),
        sa.Column("success_url", sa.String(500)),
        sa.Column("cancel_url", sa.String(500)),
        sa.Column("expires_at", sa.TIMESTAMP, nullable=False),
        _created(),
    )
    op.create_index("ix_checkout_sessions_intent", "checkout_sessions", ["payment_intent_id"])

    op.create_table(
        "webhook_endpoints",
        _id(),
        _public(),
        _merchant(),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("events", sa.String(200), nullable=False),
        sa.Column("secret_salt", sa.String(32), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        _created(),
        sa.Column("deleted_at", sa.TIMESTAMP),
    )
    op.create_index("ix_webhook_endpoints_merchant", "webhook_endpoints", ["merchant_id"])

    op.create_table(
        "webhook_events",
        _id(),
        _public(),
        _merchant(),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("source_event_id", sa.String(60), nullable=False, unique=True),
        _created(),
    )
    op.create_index("ix_webhook_events_merchant", "webhook_events", ["merchant_id", "id"])

    op.create_table(
        "webhook_deliveries",
        _id(),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("webhook_events.id"), nullable=False),
        sa.Column("endpoint_id", sa.Integer, sa.ForeignKey("webhook_endpoints.id"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("next_attempt_at", sa.TIMESTAMP),
        sa.Column("claimed_until", sa.TIMESTAMP),
        _created(),
        sa.Column("delivered_at", sa.TIMESTAMP),
        sa.UniqueConstraint("event_id", "endpoint_id", name="uq_webhook_deliveries"),
    )
    op.create_index(
        "ix_webhook_deliveries_due", "webhook_deliveries", ["status", "next_attempt_at"]
    )
    op.create_index("ix_webhook_deliveries_endpoint", "webhook_deliveries", ["endpoint_id", "id"])

    op.create_table(
        "webhook_attempts",
        _id(),
        sa.Column(
            "delivery_id", sa.Integer, sa.ForeignKey("webhook_deliveries.id"), nullable=False
        ),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("response_status", sa.Integer),
        sa.Column("error", sa.String(200)),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        _created(),
    )
    op.create_index("ix_webhook_attempts_delivery", "webhook_attempts", ["delivery_id", "id"])

    op.create_table(
        "api_error_logs",
        _id(),
        _merchant(),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("path", sa.String(200), nullable=False),
        sa.Column("status", sa.Integer, nullable=False),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("request_id", sa.String(64)),
        _created(),
    )
    op.create_index("ix_api_error_logs_merchant", "api_error_logs", ["merchant_id", "id"])


def downgrade() -> None:
    for table in (
        "api_error_logs",
        "webhook_attempts",
        "webhook_deliveries",
        "webhook_events",
        "webhook_endpoints",
        "checkout_sessions",
        "payment_intents",
        "payment_links",
        "api_keys",
        "merchants",
    ):
        op.drop_table(table)
    op.drop_index("ix_transactions_intent", "transactions")
    op.drop_column("transactions", "payment_intent_id")
    op.drop_column("users", "suspended_reason")
    op.drop_column("users", "suspended_at")
