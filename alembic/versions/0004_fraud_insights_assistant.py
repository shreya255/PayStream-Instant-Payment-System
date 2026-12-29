"""Fraud scoring, money insights and the assistant.

Additive only: new tables, and new nullable columns. Existing data is kept:

* every wallet gets a creation date: its owner's sign-up date, else its first
  payment, else now (the fraud model uses account age);
* payments made before this migration have no risk assessment and no device; the
  fraud check scores payments from here on.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29
"""

from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer, sa.Identity(), primary_key=True)


def _user() -> sa.Column:
    return sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False)


def _txn() -> sa.Column:
    return sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id"), nullable=False)


def _created() -> sa.Column:
    return sa.Column("created_at", sa.TIMESTAMP, nullable=False)


def upgrade() -> None:
    op.add_column("accounts", sa.Column("created_at", sa.TIMESTAMP))
    op.add_column("accounts", sa.Column("merchant_category", sa.String(24)))
    op.add_column("transactions", sa.Column("device_id", sa.String(64)))
    op.add_column("transactions", sa.Column("risk_score", sa.Integer))
    op.add_column("transactions", sa.Column("risk_band", sa.String(8)))
    op.add_column("transactions", sa.Column("risk_action", sa.String(12)))
    op.add_column("transactions", sa.Column("hold_until", sa.TIMESTAMP))
    op.create_index("ix_transactions_status_hold", "transactions", ["status", "hold_until"])

    op.create_table(
        "risk_assessments",
        _id(),
        _txn(),
        sa.Column("score", sa.Integer, nullable=False),
        sa.Column("band", sa.String(8), nullable=False),
        sa.Column("action", sa.String(12), nullable=False),
        sa.Column("mode", sa.String(12), nullable=False),
        sa.Column("model_version", sa.String(40)),
        sa.Column("probability", sa.Float),
        sa.Column("anomaly_percentile", sa.Float),
        sa.Column("rule_hits", sa.String(100)),
        sa.Column("reasons", sa.Text, nullable=False),
        sa.Column("features", sa.Text, nullable=False),
        _created(),
        sa.CheckConstraint("score >= 0 AND score <= 100", name="ck_risk_assessments_score"),
    )
    op.create_index("uq_risk_assessments_txn", "risk_assessments", ["transaction_id"], unique=True)
    op.create_index("ix_risk_assessments_created", "risk_assessments", ["created_at"])

    op.create_table(
        "fraud_reviews",
        _id(),
        _txn(),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("actor", sa.String(40), nullable=False),
        sa.Column("actor_user_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("note", sa.String(300)),
        _created(),
    )
    op.create_index("ix_fraud_reviews_txn", "fraud_reviews", ["transaction_id", "id"])

    op.create_table(
        "categories",
        _id(),
        _user(),
        sa.Column("name", sa.String(32), nullable=False),
        _created(),
        sa.UniqueConstraint("user_id", "name", name="uq_categories_name"),
    )
    op.create_table(
        "category_rules",
        _id(),
        _user(),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        _created(),
        sa.UniqueConstraint("user_id", "account_id", name="uq_category_rules_payee"),
    )
    op.create_table(
        "transaction_categories",
        _id(),
        _user(),
        _txn(),
        sa.Column("category", sa.String(32), nullable=False),
        _created(),
        sa.UniqueConstraint("user_id", "transaction_id", name="uq_transaction_categories"),
    )
    op.create_table(
        "budgets",
        _id(),
        _user(),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        _created(),
        sa.Column("updated_at", sa.TIMESTAMP),
        sa.UniqueConstraint("user_id", "category", name="uq_budgets_category"),
        sa.CheckConstraint("amount_cents > 0", name="ck_budgets_amount"),
    )
    op.create_table(
        "chat_conversations",
        _id(),
        _user(),
        sa.Column("title", sa.String(80), nullable=False),
        _created(),
        sa.Column("updated_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index("ix_chat_conversations_user", "chat_conversations", ["user_id", "updated_at"])
    op.create_table(
        "chat_messages",
        _id(),
        sa.Column(
            "conversation_id",
            sa.Integer,
            sa.ForeignKey("chat_conversations.id"),
            nullable=False,
        ),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("cards", sa.Text),
        sa.Column("meta", sa.Text),
        _created(),
    )
    op.create_index("ix_chat_messages_conversation", "chat_messages", ["conversation_id", "id"])

    # Wallet creation dates, for account age.
    op.execute(
        "UPDATE accounts SET created_at = "
        "(SELECT u.created_at FROM users u WHERE u.id = accounts.user_id) "
        "WHERE user_id IS NOT NULL"
    )
    op.execute(
        "UPDATE accounts SET created_at = "
        "(SELECT MIN(t.created_at) FROM transactions t "
        "WHERE t.from_account_id = accounts.id OR t.to_account_id = accounts.id) "
        "WHERE created_at IS NULL"
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    op.get_bind().execute(
        sa.text("UPDATE accounts SET created_at = :now WHERE created_at IS NULL"), {"now": now}
    )


def downgrade() -> None:
    for name in (
        "chat_messages",
        "chat_conversations",
        "budgets",
        "transaction_categories",
        "category_rules",
        "categories",
        "fraud_reviews",
        "risk_assessments",
    ):
        op.drop_table(name)
    op.drop_index("ix_transactions_status_hold", "transactions")
    with op.batch_alter_table("transactions") as batch:
        for column in ("hold_until", "risk_action", "risk_band", "risk_score", "device_id"):
            batch.drop_column(column)
    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("merchant_category")
        batch.drop_column("created_at")
