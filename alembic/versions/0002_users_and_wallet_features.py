"""Day 1: users and sign-in, wallet handles, payment descriptions, saved payees.

Only adds tables, nullable columns and columns with server defaults, so existing
accounts and transactions keep their data.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"

    op.create_table(
        "users",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("full_name", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("pin_hash", sa.String(255)),
        sa.Column("pin_failed_attempts", sa.Integer, nullable=False),
        sa.Column("pin_locked_until", sa.TIMESTAMP),
        sa.Column("login_failed_attempts", sa.Integer, nullable=False),
        sa.Column("login_locked_until", sa.TIMESTAMP),
        sa.Column("theme", sa.String(8), nullable=False),
        sa.Column("notify_payments", sa.Boolean, nullable=False),
        sa.Column("notify_security", sa.Boolean, nullable=False),
        sa.Column("notify_product", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )

    # SQLite cannot add a foreign key with ALTER TABLE; the column is added plain there.
    op.add_column("accounts", sa.Column("user_id", sa.Integer))
    op.add_column("accounts", sa.Column("handle", sa.String(32)))
    op.add_column(
        "accounts",
        sa.Column("kind", sa.String(16), nullable=False, server_default="PERSONAL"),
    )
    if not sqlite:
        op.create_foreign_key("fk_accounts_user_id", "accounts", "users", ["user_id"], ["id"])
    op.create_index("uq_accounts_user_id", "accounts", ["user_id"], unique=True)
    op.create_index("uq_accounts_handle", "accounts", ["handle"], unique=True)

    op.add_column("transactions", sa.Column("description", sa.String(140)))
    op.add_column(
        "transactions",
        sa.Column("kind", sa.String(16), nullable=False, server_default="TRANSFER"),
    )
    op.create_index(
        "ix_transactions_receiver_created", "transactions", ["to_account_id", "created_at"]
    )

    op.create_table(
        "beneficiaries",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("nickname", sa.String(60), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.Column("last_used_at", sa.TIMESTAMP),
        sa.UniqueConstraint("user_id", "account_id", name="uq_beneficiaries_payee"),
    )
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("family", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP, nullable=False),
        sa.Column("revoked_at", sa.TIMESTAMP),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family", "refresh_tokens", ["family"])


def downgrade() -> None:
    op.drop_table("refresh_tokens")
    op.drop_table("beneficiaries")
    op.drop_index("ix_transactions_receiver_created", "transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("kind")
        batch.drop_column("description")
    op.drop_index("uq_accounts_handle", "accounts")
    op.drop_index("uq_accounts_user_id", "accounts")
    with op.batch_alter_table("accounts") as batch:
        if op.get_bind().dialect.name != "sqlite":
            batch.drop_constraint("fk_accounts_user_id", type_="foreignkey")
        batch.drop_column("kind")
        batch.drop_column("handle")
        batch.drop_column("user_id")
    op.drop_table("users")
