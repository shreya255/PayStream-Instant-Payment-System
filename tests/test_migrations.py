import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import (
    TIMESTAMP,
    Boolean,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    func,
    insert,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import Session

from app.config import settings
from app.db import make_engine
from app.migrations import run_migrations
from app.models import (
    Account,
    Base,
    Beneficiary,
    Budget,
    PaymentIntent,
    RiskAssessment,
    Status,
    Transaction,
    User,
    utcnow,
)
from app.seed import (
    DEMO_BENEFICIARIES,
    DEMO_BUDGETS,
    DEMO_SALES,
    DEMO_SCREENED,
    RESERVE_CENTS,
    SAMPLE_ACCOUNTS,
    seed,
    seed_demo,
)


def legacy_tables(metadata: MetaData) -> tuple[Table, Table]:
    """The schema PayStream 0.1 made with create_all, before migrations existed."""
    accounts = Table(
        "accounts",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("owner", String(100)),
        Column("balance_cents", Integer),
    )
    transactions = Table(
        "transactions",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("idempotency_key", String(64), unique=True),
        Column("from_account_id", ForeignKey("accounts.id")),
        Column("to_account_id", ForeignKey("accounts.id")),
        Column("amount_cents", Integer),
        Column("status", String(16)),
        Column("attempts", Integer),
        Column("fraud_flagged", Boolean),
        Column("fraud_reasons", String(200)),
        Column("created_at", TIMESTAMP),
    )
    return accounts, transactions


def test_upgrades_a_0_1_database_and_keeps_its_data(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    old = MetaData()
    accounts, transactions = legacy_tables(old)
    old.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(accounts), [{"id": 1, "owner": "alice", "balance_cents": 900}])
        conn.execute(insert(accounts), [{"id": 2, "owner": "bob", "balance_cents": 100}])
        conn.execute(
            insert(transactions),
            [
                {
                    "idempotency_key": "old-1",
                    "from_account_id": 1,
                    "to_account_id": 2,
                    "amount_cents": 100,
                    "status": "COMPLETED",
                    "attempts": 1,
                    "fraud_flagged": False,
                    "created_at": utcnow(),
                }
            ],
        )

    run_migrations(engine)
    run_migrations(engine)  # a second start changes nothing

    with Session(engine) as db:
        alice = db.get(Account, 1)
        old_txn = db.scalar(select(Transaction))
        assert (alice.owner, alice.balance_cents, alice.kind, alice.handle) == (
            "alice",
            900,
            "PERSONAL",
            None,
        )
        assert (old_txn.idempotency_key, old_txn.kind, old_txn.description) == (
            "old-1",
            "TRANSFER",
            None,
        )
        version = db.execute(text("select version_num from alembic_version")).scalar()
    assert version == "0006"
    assert {"users", "beneficiaries", "refresh_tokens"} <= set(inspect(engine).get_table_names())
    engine.dispose()


def test_migrations_build_the_same_schema_as_the_models(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'new.db').as_posix()}")
    run_migrations(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    # SQLite cannot add a foreign key to an existing table, so 0002 skips that one there.
    diff = [d for d in diff if not (d[0] == "add_fk" and d[1].parent.name == "accounts")]
    assert diff == []
    engine.dispose()


def test_demo_data_is_labelled_and_money_adds_up(tmp_path, monkeypatch):
    # Rules only, so what the demo's burst of gift card payments gets is known: the
    # payments after the fifth in a minute trip the velocity rule and wait for Bob.
    monkeypatch.setattr(settings, "fraud_screening_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_enabled", False)
    engine = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    run_migrations(engine)
    from app.db import SessionLocal

    SessionLocal.configure(bind=engine)
    with SessionLocal() as db:
        seed(db)
        seed_demo(db)
        seed_demo(db)  # runs once

        users = db.scalars(select(User)).all()
        assert len(users) == 6
        assert all(u.email.endswith("@demo.example.com") and "(demo)" in u.full_name for u in users)
        assert all(u.pin_hash for u in users)
        assert {u.email for u in users if u.role == "admin"} == {"admin@demo.example.com"}
        assert {u.email for u in users if u.role == "fraud_analyst"} == {"analyst@demo.example.com"}
        shops = db.scalars(select(Account).where(Account.handle.in_(["gifthub", "pixelarcade"])))
        assert all("(demo shop)" in s.owner for s in shops)
        assert db.scalar(select(func.count()).select_from(Budget)) == len(DEMO_BUDGETS)
        # Every screened payment has its assessment; nothing scored was made up.
        screened = db.scalar(select(func.count()).select_from(RiskAssessment))
        assert screened == len(DEMO_SCREENED)
        assert db.scalar(select(func.count()).select_from(Beneficiary)) == len(DEMO_BENEFICIARIES)

        statuses = set(db.scalars(select(Transaction.status)))
        assert {Status.COMPLETED, Status.REVERSED, Status.UNKNOWN} <= statuses
        assert db.scalar(select(func.count()).where(Transaction.fraud_flagged)) >= 1

        # The demo business's sales are real payments of its links, not made-up figures.
        intents = db.scalars(select(PaymentIntent)).all()
        assert len(intents) == len(DEMO_SALES)
        outcomes = sorted(i.status for i in intents)
        assert outcomes.count("succeeded") == 6
        assert outcomes.count("refunded") == outcomes.count("requires_payment") == 1
        for i in intents:
            if i.status != "requires_payment":
                paid = db.get(Transaction, i.transaction_id)
                assert (paid.payment_intent_id, paid.amount_cents) == (i.id, i.amount_cents)

        # No money appears or vanishes: what's in accounts plus what is still held for the
        # bank equals what the accounts started with.
        in_accounts = db.scalar(select(func.sum(Account.balance_cents)))
        held = db.scalar(
            select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
                Transaction.status.in_([Status.PENDING, Status.UNKNOWN, Status.ON_HOLD])
            )
        )
        assert in_accounts + held == sum(c for _, c in SAMPLE_ACCOUNTS) + RESERVE_CENTS
        assert db.scalar(select(func.min(Account.balance_cents))) >= 0
        # The ledger agrees, entry by entry.
        from app.services import ledger

        report = ledger.verify(db)
        assert report.balanced, report
        assert report.owed_to_wallets_cents == sum(c for _, c in SAMPLE_ACCOUNTS) + RESERVE_CENTS
    engine.dispose()


def test_pre_ledger_payments_move_into_the_ledger(tmp_path):
    """A database from before the ledger, with completed, held and sent-but-unanswered payments."""
    from alembic import command
    from app.migrations import alembic_config
    from app.services import ledger

    engine = make_engine(f"sqlite:///{(tmp_path / 'pre_ledger.db').as_posix()}")
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0002")
        conn.execute(
            text(
                "INSERT INTO accounts (id, owner, balance_cents, kind) "
                "VALUES (:i, :o, :b, 'PERSONAL')"
            ),
            [{"i": 1, "o": "alice", "b": 6_000}, {"i": 2, "o": "bob", "b": 1_000}],
        )
        rows = [  # Before the ledger, held money left the balance and was kept nowhere
            ("done", 1, 2, 1_000, "COMPLETED", 1),
            ("sent", 1, 2, 2_000, "PENDING", 1),  # handed to the bank: now PROCESSING
            ("lost", 1, 2, 500, "UNKNOWN", 3),
        ]
        conn.execute(
            text(
                "INSERT INTO transactions (idempotency_key, from_account_id, to_account_id, "
                "amount_cents, status, attempts, fraud_flagged, created_at, kind) "
                "VALUES (:k, :f, :t, :a, :s, :n, 0, CURRENT_TIMESTAMP, 'TRANSFER')"
            ),
            [dict(zip("kftasn", r, strict=True)) for r in rows],
        )

    run_migrations(engine)

    with Session(engine) as db:
        txns = {t.idempotency_key: t for t in db.scalars(select(Transaction))}
        assert txns["sent"].status == "PROCESSING"
        assert {t.reference for t in txns.values()} == {"PS-00000001", "PS-00000002", "PS-00000003"}
        assert txns["lost"].next_reconcile_at is not None  # checked again straight away
        alice = db.get(Account, 1)
        assert (alice.balance_cents, alice.reserved_cents) == (6_000, 2_500)
        report = ledger.verify(db)
        assert report.balanced, report
        assert report.owed_to_wallets_cents == 6_000 + 2_500 + 1_000
        # Ledger rows can't be edited, even with plain SQL.
        with pytest.raises(Exception, match="append-only"):
            db.execute(text("UPDATE ledger_entries SET amount_cents = 1"))
        sql = db.execute(text("SELECT sql FROM sqlite_master WHERE name = 'accounts'")).scalar()
        assert "ck_accounts_balance" in sql and "ck_accounts_reserved" in sql
    engine.dispose()
