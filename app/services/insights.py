"""Money insights: categories, budgets, trends, recurring payments and unusual spending.

Read-only, except for the user's own categories, rules and budgets. All money is
integer cents and all sums are done here, in Python, never by a language model.

What counts:
* spent    completed payments out of the wallet (the dashboard's definition);
* income   completed payments into it from other people;
* demo funds are counted apart, as they are not real income.

A payment's category is, in order: the user's own choice for it, the user's rule for
that payee, a keyword in its note, then the payee (a merchant's category, or
"Friends & family" for a person). Each user's categories are their own: the other party
to a payment never sees them.
"""

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.models import (
    Account,
    AccountKind,
    Budget,
    Category,
    CategoryRule,
    Status,
    Transaction,
    TransactionCategory,
    TxnKind,
    User,
    utcnow,
)
from app.schemas import as_utc
from app.services.history import format_cents, reference

TOTAL = "*"  # the budget for all spending
DEFAULT_CATEGORIES = [
    "Food & drink",
    "Groceries",
    "Shopping",
    "Travel",
    "Transport",
    "Entertainment",
    "Bills & utilities",
    "Rent & housing",
    "Health",
    "Gifts",
    "Gaming",
    "Friends & family",
    "Other",
]
MERCHANT_CATEGORY = {
    "food_drink": "Food & drink",
    "groceries": "Groceries",
    "shopping": "Shopping",
    "travel": "Travel",
    "electronics": "Shopping",
    "gift_cards": "Gifts",
    "gaming": "Gaming",
    "utilities": "Bills & utilities",
}
KEYWORDS = {
    "Food & drink": "coffee cafe café lunch dinner breakfast brunch restaurant pizza burger "
    "drinks bar food takeaway snacks",
    "Groceries": "grocery groceries supermarket",
    "Rent & housing": "rent landlord deposit mortgage flat",
    "Bills & utilities": "electricity water internet bill bills utilities subscription phone",
    "Transport": "taxi uber bus train fuel petrol parking bike ride metro",
    "Travel": "trip travel flight hotel holiday vacation airbnb",
    "Entertainment": "cinema movie movies concert tickets ticket netflix music show theatre club",
    "Health": "pharmacy doctor gym dentist medicine",
    "Gifts": "gift birthday present",
    "Shopping": "plants clothes shoes books book shop shopping",
}
_KEYWORD_INDEX = {word: cat for cat, words in KEYWORDS.items() for word in words.split()}
_WORD = re.compile(r"[a-zà-ÿ]+")

Payee = aliased(Account, name="payee")
Payer = aliased(Account, name="payer")


@dataclass
class Row:
    """One of the wallet's payments, as insights need it."""

    id: int
    reference: str
    at: datetime
    amount_cents: int
    direction: str  # in or out
    kind: str
    status: str
    description: str | None
    counterparty: str
    counterparty_handle: str | None
    counterparty_id: int
    counterparty_kind: str
    merchant_category: str | None
    failure_reason: str | None
    category: str = "Other"


# --- months -------------------------------------------------------------------------


def month_key(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def parse_month(value: str | None) -> date:
    """'2026-12' -> date(2026, 12, 1). None means this month."""
    if not value:
        today = utcnow().date()
        return date(today.year, today.month, 1)
    match = re.fullmatch(r"(\d{4})-(\d{2})", value.strip())
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise HTTPException(422, "Months look like 2026-12.")
    return date(int(match.group(1)), int(match.group(2)), 1)


def shift_month(first: date, months: int) -> date:
    y, m = first.year, first.month + months
    while m <= 0:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return date(y, m, 1)


def month_label(first: date) -> str:
    return first.strftime("%B %Y")


def _bounds(first: date) -> tuple[datetime, datetime]:
    start = datetime(first.year, first.month, 1)
    nxt = shift_month(first, 1)
    return start, datetime(nxt.year, nxt.month, 1)


# --- loading and categorising ------------------------------------------------------------


def rows(
    db: Session,
    user: User,
    wallet: Account,
    since: datetime | None = None,
    until: datetime | None = None,
    only: int | None = None,
) -> list[Row]:
    """The wallet's payments in [since, until), newest first, each with its category.
    With `only`, just that payment (if it is the wallet's)."""
    me = wallet.id
    query = (
        select(Transaction, Payer, Payee)
        .join(Payer, Transaction.from_account_id == Payer.id)
        .join(Payee, Transaction.to_account_id == Payee.id)
        .where(or_(Transaction.from_account_id == me, Transaction.to_account_id == me))
    )
    if since is not None:
        query = query.where(Transaction.created_at >= since)
    if until is not None:
        query = query.where(Transaction.created_at < until)
    if only is not None:
        query = query.where(Transaction.id == only)
    out = []
    for txn, payer, payee in db.execute(query.order_by(Transaction.id.desc())):
        outgoing = txn.from_account_id == me
        other = payee if outgoing else payer
        status = txn.status
        if status == Status.ON_HOLD and not outgoing:
            status = Status.PENDING  # as the payee sees it
        out.append(
            Row(
                id=txn.id,
                reference=txn.reference or reference(txn.id),
                at=txn.created_at,
                amount_cents=txn.amount_cents,
                direction="out" if outgoing else "in",
                kind=txn.kind,
                status=status,
                description=txn.description,
                counterparty=(
                    "PayStream demo funds" if other.kind == AccountKind.SYSTEM else other.owner
                ),
                counterparty_handle=other.handle,
                counterparty_id=other.id,
                counterparty_kind=other.kind,
                merchant_category=other.merchant_category,
                failure_reason=txn.failure_reason if outgoing else None,
            )
        )
    _categorise(db, user, out)
    return out


def guess(description: str | None, kind: str, merchant_category: str | None) -> str:
    for word in _WORD.findall((description or "").lower()):
        if word in _KEYWORD_INDEX:
            return _KEYWORD_INDEX[word]
    if kind == AccountKind.MERCHANT:
        return MERCHANT_CATEGORY.get(merchant_category or "", "Shopping")
    if kind == AccountKind.PERSONAL:
        return "Friends & family"
    return "Other"


def _categorise(db: Session, user: User, items: list[Row]) -> None:
    if not items:
        return
    ids = [r.id for r in items]
    chosen = dict(
        db.execute(
            select(TransactionCategory.transaction_id, TransactionCategory.category).where(
                TransactionCategory.user_id == user.id, TransactionCategory.transaction_id.in_(ids)
            )
        ).all()
    )
    rules = dict(
        db.execute(
            select(CategoryRule.account_id, CategoryRule.category).where(
                CategoryRule.user_id == user.id
            )
        ).all()
    )
    for r in items:
        if r.direction == "in":
            r.category = "Demo funds" if r.kind == TxnKind.TOP_UP else "Income"
        if r.id in chosen:
            r.category = chosen[r.id]
        elif r.direction == "out" and r.counterparty_id in rules:
            r.category = rules[r.counterparty_id]
        elif r.direction == "out":
            r.category = guess(r.description, r.counterparty_kind, r.merchant_category)


def category_names(db: Session, user: User) -> list[str]:
    own = db.scalars(
        select(Category.name).where(Category.user_id == user.id).order_by(Category.name)
    ).all()
    return DEFAULT_CATEGORIES + [n for n in own if n not in DEFAULT_CATEGORIES]


def _valid_category(db: Session, user: User, name: str) -> str:
    name = name.strip()
    for known in category_names(db, user):
        if known.lower() == name.lower():
            return known
    raise HTTPException(422, f'"{name}" is not one of your categories. Add it first.')


def add_category(db: Session, user: User, name: str) -> str:
    name = " ".join(name.split())
    if not name or len(name) > 32 or name == TOTAL:
        raise HTTPException(422, "Category names are 1 to 32 characters.")
    if any(n.lower() == name.lower() for n in category_names(db, user)):
        raise HTTPException(409, "You already have that category.")
    db.add(Category(user_id=user.id, name=name))
    return name


def remove_category(db: Session, user: User, name: str) -> None:
    row = db.scalar(select(Category).where(Category.user_id == user.id, Category.name == name))
    if row is None:
        raise HTTPException(404, "Only categories you added can be removed.")
    db.delete(row)
    for model in (TransactionCategory, CategoryRule):
        for item in db.scalars(
            select(model).where(model.user_id == user.id, model.category == name)
        ):
            db.delete(item)
    budget = db.scalar(select(Budget).where(Budget.user_id == user.id, Budget.category == name))
    if budget is not None:
        db.delete(budget)


def set_category(
    db: Session,
    user: User,
    wallet: Account,
    txn_id: int,
    name: str,
    whole_payee: bool = False,
) -> str:
    """Files one of the user's payments under a category, and optionally every payment to
    the same payee from now on."""
    txn = db.get(Transaction, txn_id)
    if txn is None or wallet.id not in (txn.from_account_id, txn.to_account_id):
        raise HTTPException(404, "Transaction not found.")
    category = _valid_category(db, user, name)
    row = db.scalar(
        select(TransactionCategory).where(
            TransactionCategory.user_id == user.id, TransactionCategory.transaction_id == txn_id
        )
    )
    if row is None:
        db.add(TransactionCategory(user_id=user.id, transaction_id=txn_id, category=category))
    else:
        row.category = category
    if whole_payee and txn.from_account_id == wallet.id:
        rule = db.scalar(
            select(CategoryRule).where(
                CategoryRule.user_id == user.id, CategoryRule.account_id == txn.to_account_id
            )
        )
        if rule is None:
            db.add(CategoryRule(user_id=user.id, account_id=txn.to_account_id, category=category))
        else:
            rule.category = category
    return category


def category_of(db: Session, user: User, wallet: Account, txn_id: int) -> str | None:
    found = rows(db, user, wallet, only=txn_id)
    return found[0].category if found else None


# --- figures ------------------------------------------------------------------------------


def _spent(r: Row) -> bool:
    return r.direction == "out" and r.status == Status.COMPLETED


def _earned(r: Row) -> bool:
    return r.direction == "in" and r.status == Status.COMPLETED and r.kind == TxnKind.TRANSFER


def by_category(items: list[Row]) -> list[dict]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in items:
        if _spent(r):
            totals[r.category][0] += r.amount_cents
            totals[r.category][1] += 1
    return [
        {"category": c, "cents": v[0], "count": v[1]}
        for c, v in sorted(totals.items(), key=lambda kv: (-kv[1][0], kv[0]))
    ]


def month_figures(db: Session, user: User, wallet: Account, first: date) -> dict:
    start, end = _bounds(first)
    items = rows(db, user, wallet, start, end)
    spent = [r for r in items if _spent(r)]
    return {
        "month": month_key(first),
        "label": month_label(first),
        "spent_cents": sum(r.amount_cents for r in spent),
        "income_cents": sum(r.amount_cents for r in items if _earned(r)),
        "demo_funds_cents": sum(
            r.amount_cents
            for r in items
            if r.kind == TxnKind.TOP_UP and r.direction == "in" and r.status == Status.COMPLETED
        ),
        "payments_out": len(spent),
        "failed_out": sum(
            r.direction == "out" and r.status in (Status.FAILED, Status.REVERSED, Status.CANCELLED)
            for r in items
        ),
        "categories": by_category(items),
        "rows": items,
    }


def series(db: Session, user: User, wallet: Account, months: int = 6) -> list[dict]:
    """Income and spending for the last `months` months, oldest first, with categories."""
    this = parse_month(None)
    first = shift_month(this, -(months - 1))
    start, _ = _bounds(first)
    items = rows(db, user, wallet, start)
    buckets: dict[str, list[Row]] = defaultdict(list)
    for r in items:
        buckets[month_key(r.at)].append(r)
    out = []
    for i in range(months):
        m = shift_month(first, i)
        bucket = buckets.get(month_key(m), [])
        out.append(
            {
                "month": month_key(m),
                "label": m.strftime("%b %Y"),
                "spent_cents": sum(r.amount_cents for r in bucket if _spent(r)),
                "income_cents": sum(r.amount_cents for r in bucket if _earned(r)),
                "categories": {c["category"]: c["cents"] for c in by_category(bucket)},
            }
        )
    return out


def budgets(db: Session, user: User, wallet: Account, first: date | None = None) -> list[dict]:
    """Each budget against this month's spending, with a straight-line month-end forecast.

    The forecast works in whole days (today counts as a day gone), so it holds steady
    for the day instead of creeping every second: the Insights page and the assistant
    then quote the same figure."""
    first = first or parse_month(None)
    figures = month_figures(db, user, wallet, first)
    spent_by = {c["category"]: c["cents"] for c in figures["categories"]}
    start, end = _bounds(first)
    now = utcnow()
    whole = (end - start).days
    elapsed = (now.date() - start.date()).days + 1  # days so far, today included
    out = []
    for b in db.scalars(select(Budget).where(Budget.user_id == user.id).order_by(Budget.category)):
        spent = figures["spent_cents"] if b.category == TOTAL else spent_by.get(b.category, 0)
        share = spent / b.amount_cents
        projected = spent if now < start or now >= end else round(spent * whole / elapsed)
        out.append(
            {
                "id": b.id,
                "category": b.category,
                "label": "All spending" if b.category == TOTAL else b.category,
                "budget_cents": b.amount_cents,
                "spent_cents": spent,
                "remaining_cents": b.amount_cents - spent,
                "used_percent": round(100 * share),
                "state": "over" if share >= 1 else "warning" if share >= 0.8 else "ok",
                "projected_cents": projected,
            }
        )
    return out


def set_budget(db: Session, user: User, category: str, amount_cents: int) -> Budget:
    category = TOTAL if category == TOTAL else _valid_category(db, user, category)
    if category in ("Income", "Demo funds"):
        raise HTTPException(422, "Budgets are for spending categories.")
    row = db.scalar(select(Budget).where(Budget.user_id == user.id, Budget.category == category))
    if row is None:
        row = Budget(user_id=user.id, category=category, amount_cents=amount_cents)
        db.add(row)
    else:
        row.amount_cents, row.updated_at = amount_cents, utcnow()
    return row


def recurring(db: Session, user: User, wallet: Account) -> list[dict]:
    """Payees paid on a steady rhythm: three or more payments, roughly weekly or monthly
    apart, of similar size."""
    since = utcnow() - timedelta(days=200)
    groups: dict[int, list[Row]] = defaultdict(list)
    for r in rows(db, user, wallet, since):
        if _spent(r):
            groups[r.counterparty_id].append(r)
    out = []
    for payments in groups.values():
        if len(payments) < 3:
            continue
        payments.sort(key=lambda r: r.at)
        gaps = [
            (b.at - a.at).total_seconds() / 86_400
            for a, b in zip(payments, payments[1:], strict=False)
        ]
        gap = statistics.median(gaps)
        cadence = next((name for name, (lo, hi) in CADENCES.items() if lo <= gap <= hi), None)
        amounts = [p.amount_cents for p in payments]
        typical = statistics.median(amounts)
        steady = all(abs(a - typical) <= max(0.25 * typical, 100) for a in amounts[-3:])
        if cadence is None or not steady:
            continue
        last = payments[-1]
        out.append(
            {
                "payee": last.counterparty,
                "handle": last.counterparty_handle,
                "category": last.category,
                "typical_cents": int(typical),
                "count": len(payments),
                "cadence": cadence,
                "last_at": as_utc(last.at),
                "next_expected_at": as_utc(last.at + timedelta(days=gap)),
            }
        )
    return sorted(out, key=lambda r: r["next_expected_at"])


CADENCES = {"weekly": (5, 9), "fortnightly": (12, 16), "monthly": (26, 35)}


def unusual(db: Session, user: User, wallet: Account, first: date | None = None) -> list[dict]:
    """Spending that stands out this month: a category well above its usual level, or a
    single payment far above the usual size."""
    first = first or parse_month(None)
    history = series(db, user, wallet, 4)
    current = month_figures(db, user, wallet, first)
    out = []
    earlier = [m for m in history if m["month"] < month_key(first)][-3:]
    for c in current["categories"]:
        past = [m["categories"].get(c["category"], 0) for m in earlier]
        usual = statistics.fmean(past) if past else 0
        if usual > 0 and c["cents"] >= 1.5 * usual and c["cents"] - usual >= 2_000:
            out.append(
                {
                    "kind": "category",
                    "category": c["category"],
                    "cents": c["cents"],
                    "usual_cents": round(usual),
                    "text": f"{c['category']}: {format_cents(c['cents'])} so far, against about "
                    f"{format_cents(round(usual))} in a usual month",
                }
            )
    sizes = [
        r.amount_cents for r in rows(db, user, wallet, utcnow() - timedelta(days=90)) if _spent(r)
    ]
    if len(sizes) >= 5:
        median = statistics.median(sizes)
        for r in current["rows"]:
            if _spent(r) and r.amount_cents >= 3 * median and r.amount_cents >= 5_000:
                out.append(
                    {
                        "kind": "payment",
                        "reference": r.reference,
                        "transaction_id": r.id,
                        "cents": r.amount_cents,
                        "usual_cents": int(median),
                        "text": f"{format_cents(r.amount_cents)} to {r.counterparty} "
                        f"({r.reference}) is over three times your usual payment of "
                        f"{format_cents(int(median))}",
                    }
                )
    return out


def crossed_budgets(db: Session, user: User, wallet: Account) -> list[tuple[dict, int]]:
    """Budgets at or past 80% or 100% this month: (budget, the level reached)."""
    out = []
    for b in budgets(db, user, wallet):
        level = 100 if b["used_percent"] >= 100 else 80 if b["used_percent"] >= 80 else 0
        if level:
            out.append((b, level))
    return out


def as_row(r: Row) -> dict:
    """A payment as the assistant and the web app see it."""
    return {
        "id": r.id,
        "reference": r.reference,
        "date": r.at.date().isoformat(),
        "at": as_utc(r.at),
        "direction": r.direction,
        "amount_cents": r.amount_cents,
        "amount": format_cents(r.amount_cents),
        "counterparty": r.counterparty,
        "status": r.status,
        "category": r.category,
        "description": r.description,
        "failure_reason": r.failure_reason,
    }
