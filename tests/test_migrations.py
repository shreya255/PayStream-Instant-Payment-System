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

from app.db import make_engine
from app.migrations import run_migrations
from app.models import Account, Base, Beneficiary, Status, Transaction, User, utcnow
from app.seed import DEMO_BENEFICIARIES, RESERVE_CENTS, SAMPLE_ACCOUNTS, seed, seed_demo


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
    assert version == "0002"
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
    engine = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    run_migrations(engine)
    from app.db import SessionLocal

    SessionLocal.configure(bind=engine)
    with SessionLocal() as db:
        seed(db)
        seed_demo(db)
        seed_demo(db)  # runs once

        users = db.scalars(select(User)).all()
        assert len(users) == 5
        assert all(u.email.endswith("@demo.example.com") and "(demo)" in u.full_name for u in users)
        assert all(u.pin_hash for u in users)
        assert {u.email for u in users if u.role == "admin"} == {"admin@demo.example.com"}
        assert db.scalar(select(func.count()).select_from(Beneficiary)) == len(DEMO_BENEFICIARIES)

        statuses = set(db.scalars(select(Transaction.status)))
        assert {Status.COMPLETED, Status.REVERSED, Status.UNKNOWN} <= statuses
        assert db.scalar(select(func.count()).where(Transaction.fraud_flagged)) >= 1

        # No money appears or vanishes: what's in accounts plus what is still held for the
        # bank equals what the accounts started with.
        in_accounts = db.scalar(select(func.sum(Account.balance_cents)))
        held = db.scalar(
            select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
                Transaction.status.in_([Status.PENDING, Status.UNKNOWN])
            )
        )
        assert in_accounts + held == sum(c for _, c in SAMPLE_ACCOUNTS) + RESERVE_CENTS
        assert db.scalar(select(func.min(Account.balance_cents))) >= 0
    engine.dispose()
