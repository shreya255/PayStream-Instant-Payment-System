"""Rules that hold however a row is written.

1. Ledger entries, journals and status history are append-only. The ORM refuses to
   update or delete them, and database triggers refuse it for plain SQL too.
2. Every wallet gets an AVAILABLE and a RESERVED ledger account as it is inserted, and
   any starting balance is recorded as a balanced opening journal against the pooled
   cash account. So the ledger always explains every cent in every wallet.

These use SQLAlchemy Core on the flush's own connection, so they run inside the same
database transaction as the insert that triggered them.
"""

from sqlalchemy import DDL, Connection, event, insert, select, update

from app.models import (
    Account,
    Journal,
    JournalKind,
    LedgerAccount,
    LedgerEntry,
    LedgerPurpose,
    Side,
    TransactionEvent,
    utcnow,
)

CASH_CODE = "system:cash"
SETTLEMENT_CODE = "system:settlement"
SYSTEM_ACCOUNTS = {
    CASH_CODE: ("Simulated funds held at the partner bank", LedgerPurpose.CASH, Side.DEBIT),
    SETTLEMENT_CODE: ("Partner bank settlement", LedgerPurpose.SETTLEMENT, Side.DEBIT),
}


class ImmutableRecordError(RuntimeError):
    pass


def _refuse(mapper, _connection, target) -> None:
    raise ImmutableRecordError(f"{type(target).__name__} rows are append-only")


for _model in (LedgerEntry, Journal, TransactionEvent):
    event.listen(_model, "before_update", _refuse)
    event.listen(_model, "before_delete", _refuse)


def _sqlite_guard(table: str) -> list[DDL]:
    return [
        DDL(
            f"CREATE TRIGGER trg_{table}_no_{verb} BEFORE {verb.upper()} ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} rows are append-only'); END"
        ).execute_if(dialect="sqlite")
        for verb in ("update", "delete")
    ]


def _oracle_guard(table: str) -> DDL:
    return DDL(
        f"CREATE OR REPLACE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW BEGIN RAISE_APPLICATION_ERROR(-20001, '{table} rows are append-only'); "
        "END;"
    ).execute_if(dialect="oracle")


GUARDED_TABLES = ("ledger_entries", "journals")


def guard_ddl(table: str) -> list[DDL]:
    """The trigger statements for one table, for create_all and for migrations."""
    return [*_sqlite_guard(table), _oracle_guard(table)]


for _table in GUARDED_TABLES:
    for _ddl in guard_ddl(_table):
        event.listen(
            {"ledger_entries": LedgerEntry, "journals": Journal}[_table].__table__,
            "after_create",
            _ddl,
        )


# --- ledger accounts for every wallet -------------------------------------------


def system_ledger_account(conn: Connection, code: str) -> int:
    """The id of a system ledger account, creating it the first time."""
    found = conn.scalar(select(LedgerAccount.id).where(LedgerAccount.code == code))
    if found is not None:
        return found
    name, purpose, side = SYSTEM_ACCOUNTS[code]
    result = conn.execute(
        insert(LedgerAccount).values(
            code=code,
            name=name,
            purpose=purpose,
            normal_side=side,
            allow_negative=False,
            balance_cents=0,
            created_at=utcnow(),
        )
    )
    return result.inserted_primary_key[0]


def open_wallet_ledger(
    conn: Connection, wallet_id: int, owner: str, available: int, reserved: int = 0
) -> None:
    """Creates a wallet's ledger accounts, recording its current balances as opening entries.

    Also used by the ledger migration for wallets that existed before the ledger.
    """
    now = utcnow()
    cash_id = system_ledger_account(conn, CASH_CODE)
    opening = {LedgerPurpose.AVAILABLE: available, LedgerPurpose.RESERVED: reserved}
    for purpose, cents in opening.items():
        account_id = conn.execute(
            insert(LedgerAccount).values(
                code=f"wallet:{wallet_id}:{purpose}",
                name=f"{owner[:90]} ({purpose.lower()})",
                purpose=purpose,
                normal_side=Side.CREDIT,  # what PayStream owes the wallet's owner
                wallet_id=wallet_id,
                allow_negative=False,
                balance_cents=cents,
                created_at=now,
            )
        ).inserted_primary_key[0]
        if cents <= 0:
            continue
        journal_id = conn.execute(
            insert(Journal).values(
                reference=f"OPEN:{account_id}",
                kind=JournalKind.OPENING,
                description=f"Opening balance of {owner[:120]}",
                created_at=now,
            )
        ).inserted_primary_key[0]
        conn.execute(
            insert(LedgerEntry),
            [
                dict(
                    journal_id=journal_id,
                    ledger_account_id=cash_id,
                    side=Side.DEBIT,
                    amount_cents=cents,
                    created_at=now,
                ),
                dict(
                    journal_id=journal_id,
                    ledger_account_id=account_id,
                    side=Side.CREDIT,
                    amount_cents=cents,
                    created_at=now,
                ),
            ],
        )
        conn.execute(
            update(LedgerAccount)
            .where(LedgerAccount.id == cash_id)
            .values(balance_cents=LedgerAccount.balance_cents + cents)
        )


@event.listens_for(Account, "after_insert")
def _open_ledger_for_new_wallet(_mapper, conn: Connection, account: Account) -> None:
    open_wallet_ledger(
        conn, account.id, account.owner, account.balance_cents or 0, account.reserved_cents or 0
    )
