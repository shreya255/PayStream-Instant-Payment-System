"""Baseline: the accounts and transactions tables as PayStream 0.1 created them.

Databases created before migrations existed are stamped at this revision on startup
(see app/migrations.py), so this never runs against them.

Revision ID: 0001
Revises:
Create Date: 2026-12-21
"""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("balance_cents", sa.Integer, nullable=False),
        sa.CheckConstraint("balance_cents >= 0", name="ck_accounts_balance"),
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
        sa.Column("from_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("to_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("fraud_flagged", sa.Boolean, nullable=False),
        sa.Column("fraud_reasons", sa.String(200)),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index(
        "ix_transactions_sender_created", "transactions", ["from_account_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("transactions")
    op.drop_table("accounts")
