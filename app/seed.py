from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account

MERCHANT = "Corner Café"  # the demo shop at /checkout.html is paid into this account

SAMPLE_ACCOUNTS = [
    ("alice", 5_000_000),  # above FRAUD_AMOUNT_THRESHOLD_CENTS so the amount rule is demoable
    ("bob", 500_000),
    ("carol", 250_000),
    ("dave", 0),
    (MERCHANT, 0),
]


def seed(db: Session) -> None:
    # Adds by owner, so a database seeded before an account was added still gets it.
    existing = set(db.scalars(select(Account.owner)))
    db.add_all(Account(owner=o, balance_cents=c) for o, c in SAMPLE_ACCOUNTS if o not in existing)
    db.commit()
