"""Accounts every server needs, and development-only demo users and transactions.

Demo records are labelled: demo users have "(demo)" in their names and emails at
demo.example.com, a domain reserved for examples, and the money is simulated.
"""

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Account,
    AccountKind,
    Beneficiary,
    Role,
    Transaction,
    TransactionEvent,
    User,
    utcnow,
)
from app.schemas import TransferRequest
from app.services import fraud, history, transfers
from app.services.auth import hash_secret
from app.services.bank import SimulatedBank
from app.services.settlement import BankStatus

MERCHANT = "Corner Café"  # the demo shop at /checkout.html is paid into this account
MERCHANT_HANDLE = "cornercafe"
RESERVE = "PayStream demo reserve"
# Demo money that top-ups come from. Large enough that it never runs out in practice.
RESERVE_CENTS = 100_000_000_000

SAMPLE_ACCOUNTS = [
    ("alice", 5_000_000),  # above FRAUD_AMOUNT_THRESHOLD_CENTS so the amount rule is demoable
    ("bob", 500_000),
    ("carol", 250_000),
    ("dave", 0),
    (MERCHANT, 0),
]

DEMO_DOMAIN = "demo.example.com"
DEMO_PIN = "1234"
# (account owner in SAMPLE_ACCOUNTS, display name, handle)
DEMO_USERS = [
    ("alice", "Alice Moreno (demo)", "alice"),
    ("bob", "Bob Okafor (demo)", "bob"),
    ("carol", "Carol Chen (demo)", "carol"),
    ("dave", "Dave Patel (demo)", "dave"),
]
DEMO_ADMIN = ("admin", "Ada Admin (demo)", "ada-admin")
# Saved payees: (whose list, payee handle, nickname).
DEMO_BENEFICIARIES = [
    ("alice", "carol", "Carol, flatmate"),
    ("alice", MERCHANT_HANDLE, "Coffee"),
    ("bob", "alice", "Alice"),
    ("carol", "alice", "Alice, rent"),
]


def seed(db: Session) -> None:
    # Adds by owner, so a database seeded before an account was added still gets it.
    existing = set(db.scalars(select(Account.owner)))
    db.add_all(Account(owner=o, balance_cents=c) for o, c in SAMPLE_ACCOUNTS if o not in existing)
    if RESERVE not in existing:
        db.add(Account(owner=RESERVE, balance_cents=RESERVE_CENTS, kind=AccountKind.SYSTEM))
    db.flush()
    db.execute(
        update(Account)
        .where(Account.owner == MERCHANT, Account.handle.is_(None))
        .values(handle=MERCHANT_HANDLE, kind=AccountKind.MERCHANT)
    )
    db.commit()


class _ScriptedBank:
    """Gives each seeded payment a chosen outcome, without waiting on timeouts.

    The outcomes that stay open are written to the simulated bank's own records, so the
    reconciler later finds what the story says: "delayed" settles after
    BANK_DELAY_SECONDS, and "outage" is a .64 amount, whose outage ends after
    BANK_OUTAGE_SECONDS with the bank saying it never got the payment.
    """

    def __init__(self, outcome: str) -> None:
        self.outcome = outcome
        self.bank = SimulatedBank()

    def send(self, txn_id: int, amount_cents: int) -> None:
        if self.outcome == "ok":
            self.bank._contact(txn_id, amount_cents, book=True)
            return
        if self.outcome == "delayed":
            self.bank._contact(
                txn_id, amount_cents, book=True, settles_in=settings.bank_delay_seconds
            )
            raise TimeoutError
        if self.outcome == "outage":
            self.bank.send(txn_id, amount_cents)  # a .64 amount: raises ConnectionError
        raise TimeoutError  # "not_found": the bank never gets it

    def status(self, txn_id: int) -> BankStatus:
        if self.outcome == "not_found":
            return BankStatus.NOT_FOUND
        return self.bank.status(txn_id)


# (from, to, cents, days ago, description, outcome)
DEMO_PAYMENTS = [
    ("alice", "bob", 4_250, 160, "Concert tickets", "ok"),
    ("bob", "alice", 1_800, 150, "Lunch", "ok"),
    ("alice", MERCHANT_HANDLE, 1_275, 140, "Coffee and pastries", "ok"),
    ("carol", "alice", 12_000, 120, "Rent share", "ok"),
    ("alice", "carol", 6_400, 95, "Groceries", "ok"),
    ("alice", "dave", 25_000, 80, "Birthday gift", "ok"),
    ("alice", "carol", 1_200_000, 45, "Car deposit", "ok"),  # over the fraud amount threshold
    ("bob", "carol", 3_300, 70, "Taxi", "ok"),
    ("alice", MERCHANT_HANDLE, 980, 52, "Breakfast", "ok"),
    ("dave", "alice", 7_500, 40, "Paying back", "ok"),
    ("alice", "bob", 15_000, 33, "Weekend trip", "ok"),
    ("carol", "alice", 12_000, 27, "Rent share", "ok"),
    ("alice", MERCHANT_HANDLE, 1_640, 20, "Coffee", "ok"),
    ("alice", "carol", 2_250, 14, "Cinema", "ok"),
    ("bob", "alice", 5_600, 9, "Dinner", "ok"),
    ("alice", "dave", 3_000, 6, "Book club", "not_found"),
    ("alice", MERCHANT_HANDLE, 1_420, 4, "Coffee", "ok"),
    ("alice", "bob", 8_800, 2, "Concert", "ok"),
    ("carol", "bob", 2_563, 1, "Bike repair", "delayed"),  # .63: settles a minute after start
    ("alice", "carol", 4_064, 1, "Plants", "outage"),  # .64: held, then given back
]


def seed_demo(db: Session) -> None:
    """Development only: demo users, an admin and sample payments. Runs once."""
    if not settings.is_development:
        raise RuntimeError("demo data is for development only")
    if db.scalar(select(User.id).where(User.email.like(f"%@{DEMO_DOMAIN}"))) is not None:
        return

    password, pin = hash_secret(settings.demo_password), hash_secret(DEMO_PIN)
    by_handle: dict[str, Account] = {}
    for owner, name, handle in [*DEMO_USERS, DEMO_ADMIN]:
        role = Role.ADMIN if owner == "admin" else Role.USER
        user = User(
            email=f"{owner}@{DEMO_DOMAIN}",  # alice@..., admin@...
            full_name=name,
            password_hash=password,
            pin_hash=pin,
            role=role,
        )
        db.add(user)
        db.flush()
        account = db.scalar(
            select(Account).where(Account.owner == owner, Account.user_id.is_(None))
        )
        if account is None:
            account = Account(owner=name, balance_cents=0)
            db.add(account)
        account.owner, account.user_id, account.handle = name, user.id, handle
        db.flush()
        by_handle[handle] = account
    by_handle[MERCHANT_HANDLE] = db.scalar(select(Account).where(Account.owner == MERCHANT))
    db.commit()

    now = utcnow()
    backoff, settings.settlement_backoff_seconds = settings.settlement_backoff_seconds, 0
    try:
        for i, (src, dst, cents, days_ago, note, outcome) in enumerate(DEMO_PAYMENTS):
            req = TransferRequest(
                from_account_id=by_handle[src].id,
                to_account_id=by_handle[dst].id,
                amount_cents=cents,
            )
            txn, _ = transfers.submit(db, f"demo-seed-{i}", req, _ScriptedBank(outcome), note)
            _backdate(db, txn.id, now - timedelta(days=days_ago, hours=i % 7, minutes=13 * i % 60))
            fraud.check_transaction(txn.id)  # the same rules live payments go through
    finally:
        settings.settlement_backoff_seconds = backoff

    for saver, payee, nickname in DEMO_BENEFICIARIES:
        wallet, saved = by_handle[saver], by_handle[payee]
        assert wallet.user_id is not None
        db.add(
            Beneficiary(
                user_id=wallet.user_id,
                account_id=saved.id,
                nickname=nickname,
                last_used_at=history.last_paid_at(db, wallet.id, saved.id),
            )
        )
    db.commit()


def _backdate(db: Session, txn_id: int, when) -> None:
    """Moves a demo payment and its status history to its story's date, so charts and
    timelines read naturally. Ledger journals keep the time they were really posted:
    they are append-only, and the ledger records when money moved in this database."""
    # Plain UPDATEs, computed here: date arithmetic in SQL differs between databases.
    created, updated = db.execute(
        select(Transaction.created_at, Transaction.updated_at).where(Transaction.id == txn_id)
    ).one()
    shift = when - created
    db.execute(
        update(Transaction)
        .where(Transaction.id == txn_id)
        .values(created_at=when, updated_at=(updated or created) + shift)
    )
    events = db.execute(
        select(TransactionEvent.id, TransactionEvent.created_at).where(
            TransactionEvent.transaction_id == txn_id
        )
    ).all()
    for event_id, at in events:
        db.execute(
            update(TransactionEvent)
            .where(TransactionEvent.id == event_id)
            .values(created_at=at + shift)
        )
    db.commit()
