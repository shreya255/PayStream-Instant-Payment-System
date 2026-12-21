"""Read side of the wallet: transaction views, dashboard figures, history, CSV and receipts.

All money stays in integer cents. Dates are UTC.
"""

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fpdf import FPDF
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import Account, AccountKind, Status, Transaction, TxnKind, utcnow
from app.schemas import DayPoint, MonthPoint, Party, SummaryOut, TxnPage, TxnView

Sender = aliased(Account, name="sender")
Recipient = aliased(Account, name="recipient")

FAILED_STATES = (Status.FAILED, Status.REVERSED)
HELD_STATES = (Status.PENDING, Status.UNKNOWN)
CSV_ROW_LIMIT = 10_000


def reference(txn_id: int) -> str:
    return f"PS-{txn_id:08d}"


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


def party(account: Account) -> Party:
    if account.kind == AccountKind.SYSTEM:
        return Party(name="PayStream demo funds", handle=None)
    return Party(name=account.owner, handle=account.handle)


def view(txn: Transaction, sender: Account, recipient: Account, me: int, admin=False) -> TxnView:
    outgoing = txn.from_account_id == me
    return TxnView(
        id=txn.id,
        reference=reference(txn.id),
        kind=txn.kind,
        status=txn.status,
        direction="out" if outgoing else "in",
        amount_cents=txn.amount_cents,
        description=txn.description,
        counterparty=party(recipient if outgoing else sender),
        sender=party(sender),
        recipient=party(recipient),
        attempts=txn.attempts,
        created_at=txn.created_at,
        fraud_flagged=txn.fraud_flagged if admin else None,
        fraud_reasons=txn.fraud_reasons if admin else None,
    )


def _with_parties() -> Select:
    return (
        select(Transaction, Sender, Recipient)
        .join(Sender, Transaction.from_account_id == Sender.id)
        .join(Recipient, Transaction.to_account_id == Recipient.id)
    )


def get_view(db: Session, txn_id: int, me: int, admin=False) -> TxnView | None:
    """The transaction as `me` sees it, or None if `me` is not part of it (unless admin)."""
    row = db.execute(_with_parties().where(Transaction.id == txn_id)).first()
    if row is None:
        return None
    txn, sender, recipient = row
    if not admin and me not in (txn.from_account_id, txn.to_account_id):
        return None
    return view(txn, sender, recipient, me, admin)


# --- dashboard ----------------------------------------------------------------


def last_paid_at(db: Session, from_id: int, to_id: int) -> datetime | None:
    """When this wallet last sent a payment to that one, if ever."""
    return db.scalar(
        select(func.max(Transaction.created_at)).where(
            Transaction.from_account_id == from_id,
            Transaction.to_account_id == to_id,
            Transaction.kind == TxnKind.TRANSFER,
        )
    )


def _sum(db: Session, *conds) -> int:
    return db.scalar(select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(*conds))


def _count(db: Session, *conds) -> int:
    return db.scalar(select(func.count()).select_from(Transaction).where(*conds))


def _month_start(d: date, back: int = 0) -> date:
    y, m = d.year, d.month - back
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def summary(db: Session, account: Account) -> SummaryOut:
    me = account.id
    out = Transaction.from_account_id == me
    inc = Transaction.to_account_id == me
    done = Transaction.status == Status.COMPLETED
    now = utcnow()
    today = now.date()
    month_start = datetime.combine(_month_start(today), datetime.min.time())

    # Six calendar months for the chart, and 30 days for the spending trend.
    since = min(
        datetime.combine(_month_start(today, 5), datetime.min.time()),
        datetime.combine(today - timedelta(days=29), datetime.min.time()),
    )
    rows = db.execute(
        select(Transaction.from_account_id, Transaction.amount_cents, Transaction.created_at).where(
            or_(out, inc), done, Transaction.created_at >= since
        )
    ).all()

    months = {_month_start(today, back).strftime("%Y-%m"): [0, 0] for back in range(5, -1, -1)}
    days = {(today - timedelta(days=n)).isoformat(): 0 for n in range(29, -1, -1)}
    for from_id, cents, created in rows:
        key = created.strftime("%Y-%m")
        if key in months:
            months[key][1 if from_id == me else 0] += cents
        if from_id == me and (day := created.date().isoformat()) in days:
            days[day] += cents

    recent = db.execute(
        _with_parties().where(or_(out, inc)).order_by(Transaction.id.desc()).limit(6)
    ).all()

    return SummaryOut(
        balance_cents=account.balance_cents,
        held_cents=_sum(db, out, Transaction.status.in_(HELD_STATES)),
        received_cents=_sum(db, inc, done, Transaction.kind == TxnKind.TRANSFER),
        sent_cents=_sum(db, out, done),
        topped_up_cents=_sum(db, inc, done, Transaction.kind == TxnKind.TOP_UP),
        month_spent_cents=_sum(db, out, done, Transaction.created_at >= month_start),
        completed_count=_count(db, out, done),
        failed_count=_count(db, out, Transaction.status.in_(FAILED_STATES)),
        in_progress_count=_count(db, out, Transaction.status.in_(HELD_STATES)),
        months=[
            MonthPoint(month=k, money_in_cents=v[0], money_out_cents=v[1])
            for k, v in months.items()
        ],
        days=[DayPoint(date=k, spent_cents=v) for k, v in days.items()],
        recent=[view(t, s, r, me) for t, s, r in recent],
    )


# --- history ------------------------------------------------------------------


@dataclass
class HistoryFilter:
    q: str | None = None
    direction: str | None = None  # "in" | "out"
    status: str | None = None  # a Status, or "FAILED" for failed and reversed
    kind: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_cents: int | None = None
    max_cents: int | None = None
    sort: str = "date"  # "date" | "amount"
    order: str = "desc"


def _filtered(me: int, f: HistoryFilter) -> Select:
    conds = [or_(Transaction.from_account_id == me, Transaction.to_account_id == me)]
    if f.direction == "out":
        conds.append(Transaction.from_account_id == me)
    elif f.direction == "in":
        conds.append(Transaction.to_account_id == me)
    if f.status == "FAILED":
        conds.append(Transaction.status.in_(FAILED_STATES))
    elif f.status:
        conds.append(Transaction.status == f.status)
    if f.kind:
        conds.append(Transaction.kind == f.kind)
    if f.date_from:
        conds.append(Transaction.created_at >= datetime.combine(f.date_from, datetime.min.time()))
    if f.date_to:
        end = datetime.combine(f.date_to + timedelta(days=1), datetime.min.time())
        conds.append(Transaction.created_at < end)
    if f.min_cents is not None:
        conds.append(Transaction.amount_cents >= f.min_cents)
    if f.max_cents is not None:
        conds.append(Transaction.amount_cents <= f.max_cents)
    if f.q and (q := f.q.strip()):
        text = q.lower()
        matches = [
            func.lower(Transaction.description).contains(text, autoescape=True),
            func.lower(Sender.owner).contains(text, autoescape=True),
            func.lower(Recipient.owner).contains(text, autoescape=True),
            func.lower(Sender.handle).contains(text.removeprefix("@"), autoescape=True),
            func.lower(Recipient.handle).contains(text.removeprefix("@"), autoescape=True),
        ]
        digits = text.removeprefix("ps-").lstrip("0")
        if digits.isdigit():
            matches.append(Transaction.id == int(digits))
        conds.append(or_(*matches))
    return _with_parties().where(and_(*conds))


def _sorted(query: Select, f: HistoryFilter) -> Select:
    column = Transaction.amount_cents if f.sort == "amount" else Transaction.created_at
    if f.order == "asc":
        return query.order_by(column.asc(), Transaction.id.asc())
    return query.order_by(column.desc(), Transaction.id.desc())


def page(db: Session, me: int, f: HistoryFilter, number: int, size: int) -> TxnPage:
    query = _filtered(me, f)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(_sorted(query, f).offset((number - 1) * size).limit(size)).all()
    return TxnPage(
        items=[view(t, s, r, me) for t, s, r in rows], total=total, page=number, page_size=size
    )


def _cell(value: str | None) -> str:
    """Stops spreadsheet apps from running a cell as a formula."""
    value = value or ""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def csv_rows(db: Session, me: int, f: HistoryFilter) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    header = ["Reference", "Date (UTC)", "Direction", "Type", "Counterparty", "Handle"]
    writer.writerow([*header, "Description", "Amount (USD)", "Status"])
    rows = db.execute(_sorted(_filtered(me, f), f).limit(CSV_ROW_LIMIT)).all()
    for txn, sender, recipient in rows:
        v = view(txn, sender, recipient, me)
        writer.writerow(
            [
                v.reference,
                v.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "Received" if v.direction == "in" else "Sent",
                "Demo funds" if v.kind == TxnKind.TOP_UP else "Payment",
                _cell(v.counterparty.name),
                _cell(v.counterparty.handle),
                _cell(v.description),
                f"{v.amount_cents // 100}.{v.amount_cents % 100:02d}",
                v.status,
            ]
        )
    yield "\ufeff" + buffer.getvalue()  # BOM so Excel reads UTF-8


# --- receipts -----------------------------------------------------------------

STATUS_WORDS = {
    Status.COMPLETED: "Completed",
    Status.PENDING: "Processing",
    Status.UNKNOWN: "Awaiting bank confirmation",
    Status.FAILED: "Failed",
    Status.REVERSED: "Failed, money returned to sender",
}


def _latin1(text: str) -> str:
    # The PDF's built-in fonts cover Latin-1 only.
    return text.encode("latin-1", "replace").decode("latin-1")


def receipt_pdf(v: TxnView) -> bytes:
    pdf = FPDF(format=(148, 210))  # A5, in mm
    pdf.set_title(f"PayStream receipt {v.reference}")
    pdf.set_author("PayStream (simulated payments)")
    pdf.add_page()
    pdf.set_margins(14, 14, 14)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "PayStream", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(107, 100, 133)
    pdf.cell(
        0,
        5,
        "Payment receipt. Simulated payment: no real money moved.",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(6)
    pdf.set_text_color(42, 33, 71)
    pdf.set_font("Helvetica", "B", 22)
    pdf.cell(0, 12, format_cents(v.amount_cents), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 7, STATUS_WORDS.get(v.status, v.status), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    def handle(p: Party) -> str:
        return f"{p.name} (@{p.handle})" if p.handle else p.name

    rows = [
        ("Reference", v.reference),
        ("Date", v.created_at.strftime("%d %b %Y, %H:%M UTC")),
        ("From", handle(v.sender)),
        ("To", handle(v.recipient)),
        ("Type", "Demo funds" if v.kind == TxnKind.TOP_UP else "Payment"),
        ("Description", v.description or "None"),
        ("Bank attempts", str(v.attempts)),
    ]
    for label, value in rows:
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(107, 100, 133)
        pdf.cell(32, 7, label)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(42, 33, 71)
        pdf.multi_cell(0, 7, _latin1(value), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
