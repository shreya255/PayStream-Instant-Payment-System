"""Balance history, payment activity, the financial health score and savings goals.

All of it is worked out from the wallet's own payments. Nothing here moves money."""

from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Account, SavingsGoal, Status, Transaction, User, utcnow
from app.schemas import as_utc
from app.services import insights
from app.services.history import FAILED_STATES

# range: (number of steps, length of a step)
RANGES = {
    "1d": (24, timedelta(hours=1)),
    "1w": (28, timedelta(hours=6)),
    "1m": (30, timedelta(days=1)),
    "3m": (45, timedelta(days=2)),
    "1y": (52, timedelta(days=7)),
}
# An outgoing payment that ended this way gave the money back.
_GIVEN_BACK = {*FAILED_STATES, Status.REVERSED, Status.CANCELLED, Status.REFUNDED}


def _effect(txn: Transaction, me: int) -> int:
    """What the payment did to the available balance, as things stand now."""
    if txn.from_account_id == me:
        return 0 if txn.status in _GIVEN_BACK else -txn.amount_cents
    return txn.amount_cents if txn.status == Status.COMPLETED else 0


def balance_history(db: Session, wallet: Account, span: str) -> dict:
    """The available balance at regular points, walking back from today's balance through
    the payments since. A payment that was later returned counts as if it never happened."""
    steps, length = RANGES[span]
    now = utcnow()
    start = now - steps * length
    me = wallet.id
    txns = db.scalars(
        select(Transaction)
        .where(
            or_(Transaction.from_account_id == me, Transaction.to_account_id == me),
            Transaction.created_at >= start,
        )
        .order_by(Transaction.created_at.desc())
    ).all()
    balance = wallet.balance_cents
    points = [{"at": as_utc(now), "balance_cents": balance}]
    i = 0
    for step in range(1, steps + 1):
        moment = now - step * length
        while i < len(txns) and txns[i].created_at > moment:
            balance -= _effect(txns[i], me)
            i += 1
        points.append({"at": as_utc(moment), "balance_cents": balance})
    points.reverse()
    effects = [_effect(t, me) for t in txns]
    return {
        "range": span,
        "points": points,
        "change_cents": points[-1]["balance_cents"] - points[0]["balance_cents"],
        "in_cents": sum(e for e in effects if e > 0),
        "out_cents": -sum(e for e in effects if e < 0),
    }


def activity(db: Session, wallet: Account, weeks: int) -> list[dict]:
    """Payments per day for the last `weeks` weeks, starting on a Monday."""
    today = utcnow().date()
    first = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    days = {first + timedelta(days=n): [0, 0] for n in range((today - first).days + 1)}
    me = wallet.id
    query = select(Transaction.created_at, Transaction.amount_cents).where(
        or_(Transaction.from_account_id == me, Transaction.to_account_id == me),
        Transaction.created_at >= datetime.combine(first, datetime.min.time()),
    )
    for at, cents in db.execute(query):
        if at.date() in days:
            days[at.date()][0] += 1
            days[at.date()][1] += cents
    return [{"date": d.isoformat(), "count": c, "cents": v} for d, (c, v) in days.items()]


# --- health ---------------------------------------------------------------------------

HEALTH_DAYS = 90
SAVING_TARGET = 0.20  # keeping this share of income earns full marks
FAILURE_LIMIT = 0.20  # this share of payments failing earns none


def health(db: Session, user: User, wallet: Account) -> dict:
    """A 0 to 100 score from up to four measured parts, each shown with its own figure.
    A part with nothing to measure is left out and the others keep their proportions."""
    items = insights.rows(db, user, wallet, utcnow() - timedelta(days=HEALTH_DAYS))
    earned = sum(r.amount_cents for r in items if insights._earned(r))
    spent = sum(r.amount_cents for r in items if insights._spent(r))
    parts: list[dict] = []

    def add(key: str, label: str, weight: int, share: float, detail: str) -> None:
        score = round(100 * min(1.0, max(0.0, share)))
        parts.append(
            {"key": key, "label": label, "weight": weight, "score": score, "detail": detail}
        )

    if earned:
        kept = (earned - spent) / earned
        text = (
            f"You kept {round(100 * kept)}% of what came in"
            if kept >= 0
            else "You spent more than came in"
        )
        add("saving", "Money kept", 35, kept / SAVING_TARGET, f"{text} over {HEALTH_DAYS} days")

    budgets = insights.budgets(db, user, wallet)
    if budgets:
        marks = {"ok": 1.0, "warning": 0.6, "over": 0.0}
        within = sum(b["state"] != "over" for b in budgets)
        share = sum(marks[b["state"]] for b in budgets) / len(budgets)
        add("budgets", "Budgets", 30, share, f"{within} of {len(budgets)} within budget this month")

    sent = [r for r in items if r.direction == "out"]
    if sent:
        failed = sum(r.status in FAILED_STATES or r.status == Status.CANCELLED for r in sent)
        add(
            "reliability",
            "Payments that went through",
            20,
            1 - (failed / len(sent)) / FAILURE_LIMIT,
            f"{failed} of {len(sent)} payments didn't go through",
        )

    total = wallet.balance_cents + wallet.reserved_cents
    if total:
        waiting = wallet.reserved_cents / total
        text = (
            "Nothing is on hold" if not waiting else f"{100 * waiting:.1f}% of your money is held"
        )
        add("available", "Money available", 15, 1 - waiting, text)

    # The balance alone says little: without any payments there is no score yet.
    scored = parts if items else []
    weight = sum(p["weight"] for p in scored)
    score = round(sum(p["weight"] * p["score"] for p in scored) / weight) if weight else None
    return {"score": score, "days": HEALTH_DAYS, "parts": scored}


# --- goals ----------------------------------------------------------------------------


def saved_since(db: Session, wallet: Account, since: datetime) -> int:
    """Money in minus money out, completed payments only. Demo funds aren't income."""
    me = wallet.id

    def total(*where) -> int:
        return db.scalar(
            select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
                Transaction.status == Status.COMPLETED, Transaction.created_at >= since, *where
            )
        )

    return total(Transaction.to_account_id == me, Transaction.kind == "TRANSFER") - total(
        Transaction.from_account_id == me
    )


def goals(db: Session, user: User, wallet: Account) -> list[dict]:
    """Each goal with its progress. Goals are filled in order of their date, so the same
    saved dollar never counts towards two of them."""
    today = utcnow().date()
    used = 0
    out = []
    query = (
        select(SavingsGoal)
        .where(SavingsGoal.user_id == user.id)
        .order_by(SavingsGoal.target_date, SavingsGoal.id)
    )
    for goal in db.scalars(query):
        saved = saved_since(db, wallet, goal.created_at)
        counted = min(goal.target_cents, max(0, saved - used))
        used += counted
        days_left = max(0, (goal.target_date - today).days)
        remaining = goal.target_cents - counted
        out.append(
            {
                "id": goal.id,
                "name": goal.name,
                "target_cents": goal.target_cents,
                "target_date": goal.target_date.isoformat(),
                "saved_cents": counted,
                "percent": int(100 * counted / goal.target_cents),
                "days_left": days_left,
                # What each remaining week needs, rounded up to a whole cent.
                "weekly_cents": -(-remaining * 7 // max(7, days_left)),
                "created_at": as_utc(goal.created_at),
            }
        )
    return out


def valid_target_date(value: date) -> bool:
    return utcnow().date() < value <= utcnow().date() + timedelta(days=3660)
