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
    Budget,
    Merchant,
    PaymentIntent,
    PaymentLink,
    RiskAssessment,
    Role,
    Transaction,
    TransactionEvent,
    User,
    utcnow,
)
from app.schemas import TransferRequest
from app.services import gateway, history, insights, refunds, transfers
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
DEMO_ANALYST = ("analyst", "Ana Analyst (demo)", "ana-analyst")
# Demo shops selling what fraudsters favour, for the fraud check's examples.
# (name, handle, merchant category from app.ml.features)
DEMO_SHOPS = [
    ("GiftHub (demo shop)", "gifthub", "gift_cards"),
    ("Pixel Arcade (demo shop)", "pixelarcade", "gaming"),
]
# Monthly budgets: (user, category, cents). insights.TOTAL is all spending.
DEMO_BUDGETS = [
    ("alice", insights.TOTAL, 300_000),
    ("alice", "Food & drink", 4_000),
    ("bob", "Transport", 5_000),
]
# Payments made at startup through the live fraud check, so the fraud dashboard has
# real scores: two everyday ones, then a quick run of gift card buys by Bob from a
# device he never used. Whatever the model and rules decide is what gets stored.
# (from, to, cents, description, device)
DEMO_SCREENED = [
    ("carol", MERCHANT_HANDLE, 480, "Coffee", "seed-carol-phone"),
    ("alice", "bob", 1_250, "Lunch", "seed-alice-laptop"),
    *[("bob", "gifthub", 2_500, "Gift card", "seed-unknown-device")] * 7,
]
# Carol's demo business. Its sales go through real payment links and intents.
DEMO_BUSINESS = ("carol", "Harbor Books (demo shop)", "harborbooks", "shopping")
DEMO_LINKS = [("Book club, one month", 1_800), ("Signed first edition", 6_500)]
# (link number, who paid, days ago, what happened)
DEMO_SALES = [
    (0, "alice", 26, "paid"),
    (0, "bob", 21, "paid"),
    (1, "alice", 17, "paid"),
    (0, "dave", 12, "paid"),
    (1, "alice", 8, "refunded"),
    (0, "alice", 5, "paid"),
    (0, "bob", 3, "unpaid"),
    (0, "dave", 2, "paid"),
]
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
    db.execute(
        update(Account)
        .where(Account.owner == MERCHANT, Account.merchant_category.is_(None))
        .values(merchant_category="food_drink")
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
    """Development only: demo users, an admin, an analyst, shops, budgets and sample
    payments. Each part is added once; a database seeded earlier gets the newer parts."""
    if not settings.is_development:
        raise RuntimeError("demo data is for development only")
    if db.scalar(select(User.id).where(User.email.like(f"%@{DEMO_DOMAIN}"))) is None:
        _demo_people_and_history(db)
    _demo_analyst_shops_budgets(db)
    _demo_screened_payments(db)
    _demo_business(db)


def _demo_people_and_history(db: Session) -> None:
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
            # Their stories are set in the past, before the fraud check: not screened.
            txn, _ = transfers.submit(
                db, f"demo-seed-{i}", req, _ScriptedBank(outcome), note, screen=False
            )
            _backdate(db, txn.id, now - timedelta(days=days_ago, hours=i % 7, minutes=13 * i % 60))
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


def _wallet(db: Session, handle: str) -> Account | None:
    return db.scalar(select(Account).where(Account.handle == handle))


def _demo_analyst_shops_budgets(db: Session) -> None:
    owner, name, handle = DEMO_ANALYST
    email = f"{owner}@{DEMO_DOMAIN}"
    if db.scalar(select(User.id).where(User.email == email)) is None:
        user = User(
            email=email,
            full_name=name,
            password_hash=hash_secret(settings.demo_password),
            pin_hash=hash_secret(DEMO_PIN),
            role=Role.FRAUD_ANALYST,
        )
        db.add(user)
        db.flush()
        db.add(Account(owner=name, balance_cents=0, user_id=user.id, handle=handle))
    for shop, handle, category in DEMO_SHOPS:
        if _wallet(db, handle) is None:
            db.add(
                Account(
                    owner=shop,
                    balance_cents=0,
                    handle=handle,
                    kind=AccountKind.MERCHANT,
                    merchant_category=category,
                )
            )
    db.flush()
    for who, category, cents in DEMO_BUDGETS:
        user = db.scalar(select(User).where(User.email == f"{who}@{DEMO_DOMAIN}"))
        if user is None:
            continue
        exists = db.scalar(
            select(Budget.id).where(Budget.user_id == user.id, Budget.category == category)
        )
        if exists is None:
            db.add(Budget(user_id=user.id, category=category, amount_cents=cents))
    db.commit()


def _demo_screened_payments(db: Session) -> None:
    if not settings.fraud_screening_enabled:
        return
    if db.scalar(select(RiskAssessment.id).limit(1)) is not None:
        return
    bank = _ScriptedBank("ok")
    for i, (src, dst, cents, note, device) in enumerate(DEMO_SCREENED):
        payer, payee = _wallet(db, src), _wallet(db, dst)
        if payer is None or payee is None or payer.balance_cents < cents:
            continue
        req = TransferRequest(from_account_id=payer.id, to_account_id=payee.id, amount_cents=cents)
        transfers.submit(db, f"demo-screened-{i}", req, bank, note, device_id=device)


def _demo_business(db: Session) -> None:
    owner, name, handle, category = DEMO_BUSINESS
    user = db.scalar(select(User).where(User.email == f"{owner}@{DEMO_DOMAIN}"))
    if user is None or _wallet(db, handle) is not None:
        return
    if db.scalar(select(Merchant.id).where(Merchant.user_id == user.id)) is not None:
        return
    merchant = gateway.register(
        db,
        user,
        name=name,
        handle=handle,
        category=category,
        website="https://harborbooks.example.com",
        support_email="help@harborbooks.example.com",
    )
    links = [
        PaymentLink(
            public_id=gateway.new_id("plink"), merchant_id=merchant.id, title=t, amount_cents=c
        )
        for t, c in DEMO_LINKS
    ]
    db.add_all(links)
    db.commit()
    now = utcnow()
    for i, (n, who, days_ago, result) in enumerate(DEMO_SALES):
        link, payer = links[n], _wallet(db, who)
        when = now - timedelta(days=days_ago, hours=i % 5)
        intent, _ = gateway.create_intent(
            db, merchant, f"demo-sale-{i}", link.amount_cents, link.title, None, link
        )
        intent_id = intent.id
        if result != "unpaid" and payer is not None and payer.balance_cents >= link.amount_cents:
            req = TransferRequest(
                from_account_id=payer.id,
                to_account_id=merchant.account_id,
                amount_cents=link.amount_cents,
            )
            txn, _ = transfers.submit(
                db, "", req, _ScriptedBank("ok"), link.title, screen=False, intent_id=intent_id
            )
            if result == "refunded":
                refunds.request(db, txn.id, merchant.account_id, user.id)
            _backdate(db, txn.id, when)
            db.execute(
                update(PaymentIntent).where(PaymentIntent.id == intent_id).values(succeeded_at=when)
            )
        db.execute(
            update(PaymentIntent)
            .where(PaymentIntent.id == intent_id)
            .values(created_at=when, updated_at=when)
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
