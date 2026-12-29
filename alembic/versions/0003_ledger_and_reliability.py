"""Double-entry ledger, payment state history, reconciliation, outbox, notifications.

Additive only: new tables, and new columns that are nullable or have server defaults.
Existing data is kept and brought into the new model:

* every transaction gets its PS-00000000 reference and a first history row;
* PENDING payments that had already been sent to the bank (attempts > 0) become
  PROCESSING, the state that now means "the bank may have it";
* money held for payments in flight moves from "gone from the balance" to the wallet's
  reserved balance;
* every wallet gets AVAILABLE and RESERVED ledger accounts, opened with its current
  balances against the pooled cash account. Payments made before this migration stay in
  the transactions table; the ledger starts here, from those opening balances.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29
"""

from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

HOLDING = ("PENDING", "PROCESSING", "UNKNOWN")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer, sa.Identity(), primary_key=True)


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # --- new columns ---------------------------------------------------------------
    if dialect == "sqlite":
        # SQLite can add a CHECK only together with its column.
        op.execute(
            "ALTER TABLE accounts ADD COLUMN reserved_cents INTEGER DEFAULT '0' NOT NULL "
            "CONSTRAINT ck_accounts_reserved CHECK (reserved_cents >= 0)"
        )
    else:
        op.add_column(
            "accounts",
            sa.Column("reserved_cents", sa.Integer, nullable=False, server_default="0"),
        )
        op.create_check_constraint("ck_accounts_reserved", "accounts", "reserved_cents >= 0")

    op.add_column("transactions", sa.Column("reference", sa.String(20)))
    op.add_column("transactions", sa.Column("failure_reason", sa.String(200)))
    op.add_column("transactions", sa.Column("updated_at", sa.TIMESTAMP))
    op.add_column("transactions", sa.Column("correlation_id", sa.String(64)))
    op.add_column(
        "transactions",
        sa.Column("reconcile_attempts", sa.Integer, nullable=False, server_default="0"),
    )
    op.add_column("transactions", sa.Column("next_reconcile_at", sa.TIMESTAMP))
    op.add_column(
        "transactions",
        sa.Column("needs_review", sa.Boolean, nullable=False, server_default="0"),
    )
    op.add_column("refresh_tokens", sa.Column("rotated_at", sa.TIMESTAMP))

    # --- new tables ----------------------------------------------------------------
    op.create_table(
        "transaction_events",
        _id(),
        sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id"), nullable=False),
        sa.Column("from_status", sa.String(16)),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("actor", sa.String(40), nullable=False),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index("ix_transaction_events_txn", "transaction_events", ["transaction_id", "id"])

    op.create_table(
        "ledger_accounts",
        _id(),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("normal_side", sa.String(1), nullable=False),
        sa.Column("wallet_id", sa.Integer, sa.ForeignKey("accounts.id")),
        sa.Column("allow_negative", sa.Boolean, nullable=False),
        sa.Column("balance_cents", sa.Integer, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.CheckConstraint(
            "allow_negative = 1 OR balance_cents >= 0", name="ck_ledger_accounts_balance"
        ),
        sa.CheckConstraint("normal_side IN ('D', 'C')", name="ck_ledger_accounts_side"),
    )
    op.create_index(
        "uq_ledger_accounts_wallet", "ledger_accounts", ["wallet_id", "purpose"], unique=True
    )

    op.create_table(
        "journals",
        _id(),
        sa.Column("reference", sa.String(48), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id")),
        sa.Column("reverses_journal_id", sa.Integer, sa.ForeignKey("journals.id")),
        sa.Column("description", sa.String(200)),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index("ix_journals_txn", "journals", ["transaction_id"])

    op.create_table(
        "ledger_entries",
        _id(),
        sa.Column("journal_id", sa.Integer, sa.ForeignKey("journals.id"), nullable=False),
        sa.Column(
            "ledger_account_id", sa.Integer, sa.ForeignKey("ledger_accounts.id"), nullable=False
        ),
        sa.Column("side", sa.String(1), nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.CheckConstraint("amount_cents > 0", name="ck_ledger_entries_amount"),
        sa.CheckConstraint("side IN ('D', 'C')", name="ck_ledger_entries_side"),
    )
    op.create_index("ix_ledger_entries_account", "ledger_entries", ["ledger_account_id", "id"])
    op.create_index("ix_ledger_entries_journal", "ledger_entries", ["journal_id"])

    op.create_table(
        "reconciliation_attempts",
        _id(),
        sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id"), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("bank_status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("actor", sa.String(40), nullable=False),
        sa.Column("note", sa.String(200)),
        sa.Column("next_attempt_at", sa.TIMESTAMP),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index(
        "ix_reconciliation_attempts_txn", "reconciliation_attempts", ["transaction_id", "id"]
    )

    op.create_table(
        "sim_bank_payments",
        _id(),
        sa.Column("payment_ref", sa.Integer, nullable=False, unique=True),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("scenario", sa.String(16), nullable=False),
        sa.Column("first_contact_at", sa.TIMESTAMP, nullable=False),
        sa.Column("booked", sa.Boolean, nullable=False),
        sa.Column("settles_at", sa.TIMESTAMP),
    )

    op.create_table(
        "outbox_events",
        _id(),
        sa.Column("event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("topic", sa.String(64), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.Column("published_at", sa.TIMESTAMP),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("claimed_until", sa.TIMESTAMP),
        sa.Column("next_attempt_at", sa.TIMESTAMP),
        sa.Column("last_error", sa.String(500)),
        sa.Column("dead_at", sa.TIMESTAMP),
    )
    op.create_index("ix_outbox_events_pending", "outbox_events", ["published_at", "dead_at", "id"])

    op.create_table(
        "processed_events",
        _id(),
        sa.Column("consumer", sa.String(64), nullable=False),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("processed_at", sa.TIMESTAMP, nullable=False),
        sa.UniqueConstraint("consumer", "event_id", name="uq_processed_events"),
    )

    op.create_table(
        "dead_letters",
        _id(),
        sa.Column("consumer", sa.String(64), nullable=False),
        sa.Column("topic", sa.String(64), nullable=False),
        sa.Column("event_id", sa.String(36)),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("error", sa.String(500), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.Column("last_retry_at", sa.TIMESTAMP),
        sa.Column("resolved_at", sa.TIMESTAMP),
    )
    op.create_index("ix_dead_letters_open", "dead_letters", ["resolved_at", "id"])

    op.create_table(
        "notifications",
        _id(),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("body", sa.String(300), nullable=False),
        sa.Column("transaction_id", sa.Integer, sa.ForeignKey("transactions.id")),
        sa.Column("dedupe_key", sa.String(100), unique=True),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.Column("read_at", sa.TIMESTAMP),
        sa.Column("emailed_at", sa.TIMESTAMP),
        sa.Column("email_attempts", sa.Integer, nullable=False),
    )
    op.create_index("ix_notifications_user", "notifications", ["user_id", "id"])
    op.create_index("ix_notifications_unread", "notifications", ["user_id", "read_at"])

    op.create_table(
        "audit_logs",
        _id(),
        sa.Column("actor_user_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("target_type", sa.String(32)),
        sa.Column("target_id", sa.String(64)),
        sa.Column("ip", sa.String(45)),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("details", sa.String(1000)),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
    )
    op.create_index("ix_audit_logs_actor", "audit_logs", ["actor_user_id", "id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action", "id"])

    _backfill(bind)

    # Indexes that need the backfilled values.
    op.create_index("uq_transactions_reference", "transactions", ["reference"], unique=True)
    op.create_index(
        "ix_transactions_status_next_check", "transactions", ["status", "next_reconcile_at"]
    )

    # Ledger rows are append-only, enforced by the database too.
    for table in ("ledger_entries", "journals"):
        if dialect == "sqlite":
            for verb in ("update", "delete"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_no_{verb} BEFORE {verb.upper()} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} rows are append-only'); END"
                )
        elif dialect == "oracle":
            op.execute(
                f"CREATE OR REPLACE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE "
                f"ON {table} FOR EACH ROW BEGIN RAISE_APPLICATION_ERROR(-20001, "
                f"'{table} rows are append-only'); END;"
            )


def _backfill(bind) -> None:
    now = _now()
    accounts = sa.table(
        "accounts",
        sa.column("id", sa.Integer),
        sa.column("owner", sa.String),
        sa.column("balance_cents", sa.Integer),
        sa.column("reserved_cents", sa.Integer),
    )
    txns = sa.table(
        "transactions",
        sa.column("id", sa.Integer),
        sa.column("from_account_id", sa.Integer),
        sa.column("amount_cents", sa.Integer),
        sa.column("status", sa.String),
        sa.column("attempts", sa.Integer),
        sa.column("created_at", sa.TIMESTAMP),
        sa.column("reference", sa.String),
        sa.column("updated_at", sa.TIMESTAMP),
        sa.column("next_reconcile_at", sa.TIMESTAMP),
    )
    events = sa.table(
        "transaction_events",
        sa.column("transaction_id", sa.Integer),
        sa.column("from_status", sa.String),
        sa.column("to_status", sa.String),
        sa.column("reason", sa.String),
        sa.column("actor", sa.String),
        sa.column("created_at", sa.TIMESTAMP),
    )
    ledger_accounts = sa.table(
        "ledger_accounts",
        sa.column("id", sa.Integer),
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("purpose", sa.String),
        sa.column("normal_side", sa.String),
        sa.column("wallet_id", sa.Integer),
        sa.column("allow_negative", sa.Boolean),
        sa.column("balance_cents", sa.Integer),
        sa.column("created_at", sa.TIMESTAMP),
    )
    journals = sa.table(
        "journals",
        sa.column("id", sa.Integer),
        sa.column("reference", sa.String),
        sa.column("kind", sa.String),
        sa.column("description", sa.String),
        sa.column("created_at", sa.TIMESTAMP),
    )
    entries = sa.table(
        "ledger_entries",
        sa.column("journal_id", sa.Integer),
        sa.column("ledger_account_id", sa.Integer),
        sa.column("side", sa.String),
        sa.column("amount_cents", sa.Integer),
        sa.column("created_at", sa.TIMESTAMP),
    )

    # Transactions: reference, the new status for sent payments, first history row.
    bind.execute(
        sa.update(txns)
        .where(txns.c.status == "PENDING", txns.c.attempts > 0)
        .values(status="PROCESSING")
    )
    rows = bind.execute(sa.select(txns.c.id, txns.c.status, txns.c.created_at)).all()
    for txn_id, status, created in rows:
        bind.execute(
            sa.update(txns)
            .where(txns.c.id == txn_id)
            .values(
                reference=f"PS-{txn_id:08d}",
                updated_at=created,
                next_reconcile_at=now if status == "UNKNOWN" else None,
            )
        )
    if rows:
        bind.execute(
            sa.insert(events),
            [
                {
                    "transaction_id": txn_id,
                    "from_status": None,
                    "to_status": status,
                    "reason": "status before history was kept",
                    "actor": "migration",
                    "created_at": created,
                }
                for txn_id, status, created in rows
            ],
        )

    # Held money becomes each payer's reserved balance.
    held = dict(
        bind.execute(
            sa.select(txns.c.from_account_id, sa.func.sum(txns.c.amount_cents))
            .where(txns.c.status.in_(HOLDING))
            .group_by(txns.c.from_account_id)
        ).all()
    )
    for wallet_id, cents in held.items():
        bind.execute(
            sa.update(accounts).where(accounts.c.id == wallet_id).values(reserved_cents=cents)
        )

    # Ledger accounts with opening balances.
    wallets = bind.execute(
        sa.select(accounts.c.id, accounts.c.owner, accounts.c.balance_cents).order_by(accounts.c.id)
    ).all()
    if not wallets:
        return

    def open_account(code: str, name: str, purpose: str, side: str, wallet_id, cents: int) -> int:
        return bind.execute(
            sa.insert(ledger_accounts)
            .values(
                code=code,
                name=name[:120],
                purpose=purpose,
                normal_side=side,
                wallet_id=wallet_id,
                allow_negative=False,
                balance_cents=cents,
                created_at=now,
            )
            .returning(ledger_accounts.c.id)
        ).scalar_one()

    cash_total = 0
    cash_id = open_account(
        "system:cash", "Simulated funds held at the partner bank", "CASH", "D", None, 0
    )
    open_account("system:settlement", "Partner bank settlement", "SETTLEMENT", "D", None, 0)
    for wallet_id, owner, available in wallets:
        for purpose, cents in (("AVAILABLE", available), ("RESERVED", held.get(wallet_id, 0))):
            account_id = open_account(
                f"wallet:{wallet_id}:{purpose}",
                f"{owner[:90]} ({purpose.lower()})",
                purpose,
                "C",
                wallet_id,
                cents,
            )
            if cents <= 0:
                continue
            journal_id = bind.execute(
                sa.insert(journals)
                .values(
                    reference=f"OPEN:{account_id}",
                    kind="OPENING",
                    description=f"Opening balance of {owner[:120]} (ledger migration)",
                    created_at=now,
                )
                .returning(journals.c.id)
            ).scalar_one()
            bind.execute(
                sa.insert(entries),
                [
                    dict(
                        journal_id=journal_id,
                        ledger_account_id=cash_id,
                        side="D",
                        amount_cents=cents,
                        created_at=now,
                    ),
                    dict(
                        journal_id=journal_id,
                        ledger_account_id=account_id,
                        side="C",
                        amount_cents=cents,
                        created_at=now,
                    ),
                ],
            )
            cash_total += cents
    bind.execute(
        sa.update(ledger_accounts)
        .where(ledger_accounts.c.id == cash_id)
        .values(balance_cents=cash_total)
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("ledger_entries", "journals"):
        if bind.dialect.name == "sqlite":
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_update")
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_delete")
        elif bind.dialect.name == "oracle":
            op.execute(f"DROP TRIGGER trg_{table}_immutable")
    for table in (
        "audit_logs",
        "notifications",
        "dead_letters",
        "processed_events",
        "outbox_events",
        "sim_bank_payments",
        "reconciliation_attempts",
        "ledger_entries",
        "journals",
        "ledger_accounts",
        "transaction_events",
    ):
        op.drop_table(table)
    op.drop_index("ix_transactions_status_next_check", "transactions")
    op.drop_index("uq_transactions_reference", "transactions")
    # Payments that were PROCESSING go back to PENDING, as before this migration.
    op.execute("UPDATE transactions SET status = 'PENDING' WHERE status = 'PROCESSING'")
    with op.batch_alter_table("refresh_tokens") as batch:
        batch.drop_column("rotated_at")
    with op.batch_alter_table("transactions") as batch:
        for column in (
            "needs_review",
            "next_reconcile_at",
            "reconcile_attempts",
            "correlation_id",
            "updated_at",
            "failure_reason",
            "reference",
        ):
            batch.drop_column(column)
    with op.batch_alter_table("accounts") as batch:
        if bind.dialect.name != "sqlite":
            batch.drop_constraint("ck_accounts_reserved", type_="check")
        batch.drop_column("reserved_cents")
