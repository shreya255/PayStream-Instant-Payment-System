"""The double-entry ledger. Every movement of money is one balanced journal.

Each wallet has two ledger accounts, AVAILABLE and RESERVED, both credit-normal: they are
what PayStream owes the wallet's owner. They are backed by the debit-normal CASH account
(the simulated pooled funds at the partner bank), so at all times

    CASH + SETTLEMENT = sum of every wallet's AVAILABLE + RESERVED

and every journal's debits equal its credits. Entries are never changed or deleted: a
failed payment's hold comes back through a compensating RELEASE journal, and a refund
through REFUND_HOLD and REFUND journals, each pointing at the journal it undoes.

post() writes the entries, the ledger account balances and the wallet balances in the
caller's database transaction, so they commit or roll back together. Balances are updated
in ascending id order (wallet rows first, then ledger rows), so two concurrent journals
touching the same accounts queue instead of deadlocking. CHECK constraints stop any
balance that may not go negative from doing so, even if a caller forgot to check.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.context import get_correlation_id
from app.models import (
    Account,
    Journal,
    JournalKind,
    LedgerAccount,
    LedgerEntry,
    LedgerPurpose,
    Side,
    Status,
    Transaction,
    TxnKind,
)
from app.models.hooks import SETTLEMENT_CODE, system_ledger_account


class LedgerError(RuntimeError):
    pass


class UnbalancedJournal(LedgerError):
    pass


class DuplicatePosting(LedgerError):
    """This step of this transaction was already posted."""


class NegativeBalance(LedgerError):
    """A posting would take a balance below zero."""


@dataclass(frozen=True)
class Line:
    ledger_account_id: int
    side: Side
    amount_cents: int


def debit(account_id: int, cents: int) -> Line:
    return Line(account_id, Side.DEBIT, cents)


def credit(account_id: int, cents: int) -> Line:
    return Line(account_id, Side.CREDIT, cents)


# --- account lookups ----------------------------------------------------------


def wallet_account(db: Session, wallet_id: int, purpose: LedgerPurpose) -> int:
    found = db.scalar(
        select(LedgerAccount.id).where(
            LedgerAccount.wallet_id == wallet_id, LedgerAccount.purpose == purpose
        )
    )
    if found is None:
        raise LedgerError(f"wallet {wallet_id} has no {purpose} ledger account")
    return found


def settlement_account(db: Session) -> int:
    return system_ledger_account(db.connection(), SETTLEMENT_CODE)


def journal_reference(txn: Transaction, kind: JournalKind) -> str:
    return f"{txn.reference}:{kind}"


# --- posting ------------------------------------------------------------------


def post(
    db: Session,
    *,
    reference: str,
    kind: JournalKind,
    lines: list[Line],
    transaction_id: int | None = None,
    reverses: Journal | None = None,
    description: str | None = None,
) -> Journal:
    """Writes one balanced journal and applies it to the balances. Does not commit."""
    if not lines:
        raise UnbalancedJournal("a journal needs entries")
    for line in lines:
        if not isinstance(line.amount_cents, int) or line.amount_cents <= 0:
            raise UnbalancedJournal("entry amounts are positive whole cents")
    debits = sum(x.amount_cents for x in lines if x.side == Side.DEBIT)
    credits = sum(x.amount_cents for x in lines if x.side == Side.CREDIT)
    if debits != credits:
        raise UnbalancedJournal(f"{reference}: debits {debits} != credits {credits}")

    db.flush()  # anything else pending, so an integrity error below is about this journal
    journal = Journal(
        reference=reference,
        kind=kind,
        transaction_id=transaction_id,
        reverses_journal_id=reverses.id if reverses else None,
        description=description,
        correlation_id=get_correlation_id(),
    )
    db.add(journal)
    try:
        db.flush()
    except IntegrityError as exc:
        raise DuplicatePosting(reference) from exc
    db.add_all(
        LedgerEntry(
            journal_id=journal.id,
            ledger_account_id=x.ledger_account_id,
            side=x.side,
            amount_cents=x.amount_cents,
        )
        for x in lines
    )

    # Net change per ledger account, signed by each account's normal side.
    ids = {x.ledger_account_id for x in lines}
    meta = {
        row.id: row
        for row in db.execute(
            select(
                LedgerAccount.id,
                LedgerAccount.normal_side,
                LedgerAccount.wallet_id,
                LedgerAccount.purpose,
            ).where(LedgerAccount.id.in_(ids))
        )
    }
    if len(meta) != len(ids):
        raise LedgerError(f"{reference}: unknown ledger account")
    delta: dict[int, int] = defaultdict(int)
    for x in lines:
        sign = 1 if x.side == meta[x.ledger_account_id].normal_side else -1
        delta[x.ledger_account_id] += sign * x.amount_cents

    wallet_delta: dict[int, dict[str, int]] = defaultdict(dict)
    for account_id, change in delta.items():
        row = meta[account_id]
        if change and row.wallet_id is not None:
            column = "balance_cents" if row.purpose == LedgerPurpose.AVAILABLE else "reserved_cents"
            wallet_delta[row.wallet_id][column] = change

    try:
        for wallet_id in sorted(wallet_delta):
            values = {
                column: getattr(Account, column) + change
                for column, change in wallet_delta[wallet_id].items()
            }
            db.execute(update(Account).where(Account.id == wallet_id).values(**values))
        for account_id in sorted(delta):
            if delta[account_id]:
                db.execute(
                    update(LedgerAccount)
                    .where(LedgerAccount.id == account_id)
                    .values(balance_cents=LedgerAccount.balance_cents + delta[account_id])
                )
        db.flush()
    except IntegrityError as exc:
        raise NegativeBalance(reference) from exc

    db.info.setdefault("touched_wallets", set()).update(wallet_delta)
    return journal


# --- the postings payments make ---------------------------------------------------


def reserve(db: Session, txn: Transaction) -> Journal:
    """Payer's available -> payer's reserved, when a payment is accepted."""
    cents = txn.amount_cents
    return post(
        db,
        reference=journal_reference(txn, JournalKind.RESERVE),
        kind=JournalKind.RESERVE,
        transaction_id=txn.id,
        description="Hold for payment",
        lines=[
            debit(wallet_account(db, txn.from_account_id, LedgerPurpose.AVAILABLE), cents),
            credit(wallet_account(db, txn.from_account_id, LedgerPurpose.RESERVED), cents),
        ],
    )


def settle(db: Session, txn: Transaction) -> Journal:
    """Payer's reserved -> receiver's available. A bank payment passes through the
    settlement account on the way, which records that the bank moved it."""
    cents = txn.amount_cents
    held = wallet_account(db, txn.from_account_id, LedgerPurpose.RESERVED)
    receiver = wallet_account(db, txn.to_account_id, LedgerPurpose.AVAILABLE)
    if txn.kind == TxnKind.TRANSFER:
        bank = settlement_account(db)
        lines = [
            debit(held, cents),
            credit(bank, cents),
            debit(bank, cents),
            credit(receiver, cents),
        ]
    else:  # demo funds never leave PayStream
        lines = [debit(held, cents), credit(receiver, cents)]
    return post(
        db,
        reference=journal_reference(txn, JournalKind.SETTLE),
        kind=JournalKind.SETTLE,
        transaction_id=txn.id,
        description="Payment delivered",
        lines=lines,
    )


def release(db: Session, txn: Transaction) -> Journal:
    """Compensates the RESERVE journal: the hold goes back to the payer."""
    cents = txn.amount_cents
    return post(
        db,
        reference=journal_reference(txn, JournalKind.RELEASE),
        kind=JournalKind.RELEASE,
        transaction_id=txn.id,
        reverses=_journal(db, txn, JournalKind.RESERVE),
        description="Hold released",
        lines=[
            debit(wallet_account(db, txn.from_account_id, LedgerPurpose.RESERVED), cents),
            credit(wallet_account(db, txn.from_account_id, LedgerPurpose.AVAILABLE), cents),
        ],
    )


def hold_refund(db: Session, txn: Transaction) -> Journal:
    """Receiver's available -> receiver's reserved, so the refund cannot be spent first."""
    cents = txn.amount_cents
    return post(
        db,
        reference=journal_reference(txn, JournalKind.REFUND_HOLD),
        kind=JournalKind.REFUND_HOLD,
        transaction_id=txn.id,
        description="Hold for refund",
        lines=[
            debit(wallet_account(db, txn.to_account_id, LedgerPurpose.AVAILABLE), cents),
            credit(wallet_account(db, txn.to_account_id, LedgerPurpose.RESERVED), cents),
        ],
    )


def refund(db: Session, txn: Transaction) -> Journal:
    """Compensates the SETTLE journal: receiver's held refund -> payer's available."""
    cents = txn.amount_cents
    return post(
        db,
        reference=journal_reference(txn, JournalKind.REFUND),
        kind=JournalKind.REFUND,
        transaction_id=txn.id,
        reverses=_journal(db, txn, JournalKind.SETTLE),
        description="Refund",
        lines=[
            debit(wallet_account(db, txn.to_account_id, LedgerPurpose.RESERVED), cents),
            credit(wallet_account(db, txn.from_account_id, LedgerPurpose.AVAILABLE), cents),
        ],
    )


def _journal(db: Session, txn: Transaction, kind: JournalKind) -> Journal | None:
    return db.scalar(select(Journal).where(Journal.reference == journal_reference(txn, kind)))


def posted(db: Session, txn: Transaction, kind: JournalKind) -> bool:
    return _journal(db, txn, kind) is not None


# --- reading ------------------------------------------------------------------


def entries_for(db: Session, txn_id: int) -> list[dict]:
    """A transaction's journals and entries, oldest first, for receipts and admins."""
    rows = db.execute(
        select(Journal, LedgerEntry, LedgerAccount)
        .join(LedgerEntry, LedgerEntry.journal_id == Journal.id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.ledger_account_id)
        .where(Journal.transaction_id == txn_id)
        .order_by(Journal.id, LedgerEntry.id)
    ).all()
    journals: dict[int, dict] = {}
    for journal, entry, account in rows:
        item = journals.setdefault(
            journal.id,
            {
                "reference": journal.reference,
                "kind": journal.kind,
                "created_at": journal.created_at,
                "reverses": None,
                "entries": [],
            },
        )
        if journal.reverses_journal_id:
            item["reverses"] = db.scalar(
                select(Journal.reference).where(Journal.id == journal.reverses_journal_id)
            )
        item["entries"].append(
            {
                "account": account.code,
                "account_name": account.name,
                "side": "debit" if entry.side == Side.DEBIT else "credit",
                "amount_cents": entry.amount_cents,
            }
        )
    return list(journals.values())


@dataclass
class LedgerReport:
    """The result of checking the ledger against itself and against the wallets."""

    total_debits_cents: int = 0
    total_credits_cents: int = 0
    journals: int = 0
    unbalanced_journals: list[str] = field(default_factory=list)
    account_mismatches: list[str] = field(default_factory=list)
    wallet_mismatches: list[str] = field(default_factory=list)
    hold_mismatches: list[str] = field(default_factory=list)
    cash_cents: int = 0
    settlement_cents: int = 0
    owed_to_wallets_cents: int = 0

    @property
    def balanced(self) -> bool:
        return (
            self.total_debits_cents == self.total_credits_cents
            and not self.unbalanced_journals
            and not self.account_mismatches
            and not self.wallet_mismatches
            and not self.hold_mismatches
            and self.cash_cents + self.settlement_cents == self.owed_to_wallets_cents
        )


HOLDING_STATES = (Status.PENDING, Status.ON_HOLD, Status.PROCESSING, Status.UNKNOWN)


def verify(db: Session) -> LedgerReport:
    """Recomputes every balance from the entries and compares. Read-only."""
    report = LedgerReport()
    is_debit = LedgerEntry.side == Side.DEBIT
    debits = func.coalesce(func.sum(case((is_debit, LedgerEntry.amount_cents), else_=0)), 0)
    credits = func.coalesce(func.sum(case((is_debit, 0), else_=LedgerEntry.amount_cents)), 0)

    report.total_debits_cents, report.total_credits_cents = db.execute(
        select(debits, credits)
    ).one()
    report.journals = db.scalar(select(func.count()).select_from(Journal))
    for reference, d, c in db.execute(
        select(Journal.reference, debits, credits)
        .join(LedgerEntry, LedgerEntry.journal_id == Journal.id)
        .group_by(Journal.id, Journal.reference)
        .having(debits != credits)
    ):
        report.unbalanced_journals.append(f"{reference}: debits {d}, credits {c}")

    computed = {
        account_id: (d, c)
        for account_id, d, c in db.execute(
            select(LedgerEntry.ledger_account_id, debits, credits).group_by(
                LedgerEntry.ledger_account_id
            )
        )
    }
    by_wallet: dict[int, dict[str, int]] = defaultdict(dict)
    for account in db.scalars(select(LedgerAccount)):
        d, c = computed.get(account.id, (0, 0))
        expected = d - c if account.normal_side == Side.DEBIT else c - d
        if expected != account.balance_cents:
            report.account_mismatches.append(
                f"{account.code}: stored {account.balance_cents}, entries say {expected}"
            )
        if account.purpose == LedgerPurpose.CASH:
            report.cash_cents += expected
        elif account.purpose == LedgerPurpose.SETTLEMENT:
            report.settlement_cents += expected
        else:
            report.owed_to_wallets_cents += expected
            by_wallet[account.wallet_id][account.purpose] = expected

    held_out = dict(
        db.execute(
            select(Transaction.from_account_id, func.sum(Transaction.amount_cents))
            .where(Transaction.status.in_(HOLDING_STATES))
            .group_by(Transaction.from_account_id)
        ).all()
    )
    held_refunds = dict(
        db.execute(
            select(Transaction.to_account_id, func.sum(Transaction.amount_cents))
            .where(Transaction.status == Status.REFUND_PENDING)
            .group_by(Transaction.to_account_id)
        ).all()
    )
    for wallet in db.scalars(select(Account)):
        ledger = by_wallet.get(wallet.id, {})
        available = ledger.get(LedgerPurpose.AVAILABLE)
        reserved = ledger.get(LedgerPurpose.RESERVED)
        if available != wallet.balance_cents or reserved != wallet.reserved_cents:
            report.wallet_mismatches.append(
                f"wallet {wallet.id}: wallet says {wallet.balance_cents}/{wallet.reserved_cents}, "
                f"ledger says {available}/{reserved}"
            )
        expected_hold = held_out.get(wallet.id, 0) + held_refunds.get(wallet.id, 0)
        if (reserved or 0) != expected_hold:
            report.hold_mismatches.append(
                f"wallet {wallet.id}: reserved {reserved}, payments in flight {expected_hold}"
            )
    return report
