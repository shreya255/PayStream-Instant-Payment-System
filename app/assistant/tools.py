"""The assistant's tools. Read-only, and bound to one user on the server.

A ToolBox is made for the signed-in user and their wallet. No tool takes a user, an
account or a raw query as an argument, so nothing the model writes can point a tool at
someone else's data. Arguments are checked against each tool's schema before it runs.

Every result carries:
* data   structured figures, money in integer cents;
* facts  short sentences built here from those figures, with amounts already
         formatted, for the model to quote and for answers without a model;
* card   what the web app draws beside the answer (a list, a chart, a budget).
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, RiskAssessment, Status, Transaction, User, utcnow
from app.services import history, insights
from app.services.history import format_cents

FAILED = (Status.FAILED, Status.REVERSED, Status.CANCELLED)
MonthArg = Field(default=None, pattern=r"^\d{4}-\d{2}$", description="Month as YYYY-MM")


class NoArgs(BaseModel):
    pass


class HistoryArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=20)
    direction: Literal["in", "out"] | None = None
    days: int | None = Field(default=None, ge=1, le=366)


class StatusArgs(BaseModel):
    reference: str = Field(pattern=r"^PS-\d{8}$", description="Payment reference, PS-00000042")


class MonthArgs(BaseModel):
    month: str | None = MonthArg


class CategoryArgs(BaseModel):
    category: str | None = Field(default=None, max_length=32)
    month: str | None = MonthArg


class CompareArgs(BaseModel):
    month: str | None = MonthArg
    previous: str | None = MonthArg


class LargestArgs(BaseModel):
    n: int = Field(default=5, ge=1, le=20)
    month: str | None = MonthArg
    direction: Literal["in", "out"] = "out"


class LimitArgs(BaseModel):
    limit: int = Field(default=5, ge=1, le=20)


class AlertArgs(BaseModel):
    days: int = Field(default=90, ge=1, le=366)


@dataclass
class ToolResult:
    tool: str
    args: dict
    data: dict
    facts: list[str]
    card: dict | None = None
    error: str | None = None

    def for_model(self) -> dict:
        """What the language model sees: facts plus compact data."""
        return {"tool": self.tool, "facts": self.facts, "data": _compact(self.data)}


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    run: Callable[..., ToolResult]


def _compact(data):
    if isinstance(data, dict):
        return {k: _compact(v) for k, v in data.items() if k not in ("at", "id")}
    if isinstance(data, list):
        return [_compact(v) for v in data[:20]]
    return data


def _when(first) -> str:
    return insights.month_label(first)


@dataclass
class ToolBox:
    db: Session
    user: User
    wallet: Account
    calls: list[str] = field(default_factory=list)

    # --- registry -------------------------------------------------------------------

    def tools(self) -> dict[str, Tool]:
        return {
            "get_wallet_balance": Tool(
                "get_wallet_balance",
                "The money available in the user's wallet, and any held for payments.",
                NoArgs,
                self.get_wallet_balance,
            ),
            "get_transaction_history": Tool(
                "get_transaction_history",
                "The user's most recent payments, in or out, newest first.",
                HistoryArgs,
                self.get_transaction_history,
            ),
            "get_transaction_status": Tool(
                "get_transaction_status",
                "The status and history of one of the user's payments, by reference.",
                StatusArgs,
                self.get_transaction_status,
            ),
            "get_monthly_expenses": Tool(
                "get_monthly_expenses",
                "Money spent and received in a month (default this month).",
                MonthArgs,
                self.get_monthly_expenses,
            ),
            "get_category_spending": Tool(
                "get_category_spending",
                "Spending by category in a month, or for one category.",
                CategoryArgs,
                self.get_category_spending,
            ),
            "compare_monthly_spending": Tool(
                "compare_monthly_spending",
                "Compares spending in a month with the month before it.",
                CompareArgs,
                self.compare_monthly_spending,
            ),
            "get_largest_transactions": Tool(
                "get_largest_transactions",
                "The user's largest completed payments, optionally in one month.",
                LargestArgs,
                self.get_largest_transactions,
            ),
            "get_failed_transactions": Tool(
                "get_failed_transactions",
                "The user's payments that failed or were cancelled, with the reason.",
                LimitArgs,
                self.get_failed_transactions,
            ),
            "get_budget_status": Tool(
                "get_budget_status",
                "The user's monthly budgets against spending so far.",
                MonthArgs,
                self.get_budget_status,
            ),
            "get_fraud_alerts": Tool(
                "get_fraud_alerts",
                "The user's own payments the security check flagged, with the reasons.",
                AlertArgs,
                self.get_fraud_alerts,
            ),
            "generate_spending_summary": Tool(
                "generate_spending_summary",
                "A month's financial summary: balance, spending, income, categories, budgets.",
                MonthArgs,
                self.generate_spending_summary,
            ),
        }

    def run(self, name: str, args: dict | None = None, allowed: set[str] | None = None):
        """Runs one tool after checking it is allowed and its arguments are valid."""
        tools = self.tools()
        if name not in tools or (allowed is not None and name not in allowed):
            return ToolResult(name, args or {}, {}, [], error="This tool is not available.")
        tool = tools[name]
        try:
            parsed = tool.args.model_validate(args or {})
        except ValidationError as exc:
            problem = exc.errors()[0].get("msg", "invalid arguments")
            return ToolResult(name, args or {}, {}, [], error=f"Invalid arguments: {problem}")
        self.calls.append(name)
        return tool.run(**parsed.model_dump())

    # --- the tools ----------------------------------------------------------------------

    def get_wallet_balance(self) -> ToolResult:
        wallet = self.db.get(Account, self.wallet.id, populate_existing=True)
        data = {
            "available_cents": wallet.balance_cents,
            "held_cents": wallet.reserved_cents,
        }
        facts = [f"Available balance: {format_cents(wallet.balance_cents)}."]
        if wallet.reserved_cents:
            facts.append(f"Held for payments in progress: {format_cents(wallet.reserved_cents)}.")
        return ToolResult("get_wallet_balance", {}, data, facts, {"type": "balance", **data})

    def _transactions_card(self, title: str, items: list[dict]) -> dict:
        keep = ("id", "reference", "date", "direction", "amount_cents", "counterparty")
        rows = [{k: r[k] for k in keep} | {"status": r["status"]} for r in items]
        return {"type": "transactions", "title": title, "rows": rows}

    def _row_fact(self, r: dict) -> str:
        arrow = "to" if r["direction"] == "out" else "from"
        note = f' "{r["description"]}"' if r.get("description") else ""
        return (
            f"{r['date']}: {r['amount']} {arrow} {r['counterparty']}{note}, "
            f"{r['status'].lower().replace('_', ' ')} ({r['reference']})."
        )

    def get_transaction_history(self, limit: int, direction, days) -> ToolResult:
        since = utcnow() - timedelta(days=days) if days else None
        items = [
            insights.as_row(r)
            for r in insights.rows(self.db, self.user, self.wallet, since)
            if direction is None or r.direction == direction
        ][:limit]
        facts = [self._row_fact(r) for r in items] or ["No payments found."]
        return ToolResult(
            "get_transaction_history",
            {"limit": limit, "direction": direction, "days": days},
            {"payments": items},
            facts,
            self._transactions_card("Recent payments", items),
        )

    def get_transaction_status(self, reference: str) -> ToolResult:
        txn_id = self.db.scalar(select(Transaction.id).where(Transaction.reference == reference))
        found = insights.rows(self.db, self.user, self.wallet, only=txn_id) if txn_id else []
        if not found:  # not the user's, or no such payment: the same answer
            return ToolResult(
                "get_transaction_status",
                {"reference": reference},
                {"found": False},
                [f"No payment {reference} in this account."],
            )
        row = insights.as_row(found[0])
        steps = history.timeline(
            self.db,
            row["id"],
            self.user.id,
            payee_view=row["direction"] == "in",
        )
        facts = [self._row_fact(row)]
        if row.get("failure_reason"):
            facts.append(f"Reason: {row['failure_reason']}.")
        for step in steps[-4:]:
            why = f": {step.reason}" if step.reason else ""
            facts.append(f"{step.at:%Y-%m-%d %H:%M} UTC, {step.status.lower()}{why}.")
        return ToolResult(
            "get_transaction_status",
            {"reference": reference},
            {"found": True, "payment": row, "steps": [s.model_dump() for s in steps]},
            facts,
            self._transactions_card(reference, [row]),
        )

    def get_monthly_expenses(self, month: str | None) -> ToolResult:
        first = insights.parse_month(month)
        f = insights.month_figures(self.db, self.user, self.wallet, first)
        data = {k: f[k] for k in ("month", "spent_cents", "income_cents", "payments_out")}
        data["demo_funds_cents"] = f["demo_funds_cents"]
        data["top_categories"] = f["categories"][:5]
        so_far = " so far" if month is None else ""
        facts = [
            f"Spent in {_when(first)}{so_far}: {format_cents(f['spent_cents'])} "
            f"across {f['payments_out']} completed payments.",
            f"Received from other people in {_when(first)}: {format_cents(f['income_cents'])}.",
        ]
        if f["demo_funds_cents"]:
            facts.append(f"Demo funds added: {format_cents(f['demo_funds_cents'])}.")
        for c in f["categories"][:3]:
            facts.append(f"{c['category']}: {format_cents(c['cents'])} ({c['count']} payments).")
        card = {
            "type": "stat",
            "title": _when(first),
            "items": [
                {"label": "Spent", "cents": f["spent_cents"]},
                {"label": "Received", "cents": f["income_cents"]},
            ],
        }
        return ToolResult("get_monthly_expenses", {"month": data["month"]}, data, facts, card)

    def get_category_spending(self, category: str | None, month: str | None) -> ToolResult:
        first = insights.parse_month(month)
        f = insights.month_figures(self.db, self.user, self.wallet, first)
        cats = f["categories"]
        args = {"category": category, "month": insights.month_key(first)}
        if category:
            match = next((c for c in cats if c["category"].lower() == category.lower()), None)
            cents = match["cents"] if match else 0
            count = match["count"] if match else 0
            name = match["category"] if match else category
            facts = [f"{name} in {_when(first)}: {format_cents(cents)} across {count} payments."]
            data = {"category": name, "cents": cents, "count": count, "month": args["month"]}
            items = [r for r in f["rows"] if r.category == name and insights._spent(r)]
            facts += [
                self._row_fact(insights.as_row(r))
                for r in sorted(items, key=lambda r: -r.amount_cents)[:5]
            ]
            card = {
                "type": "categories",
                "title": f"{name}, {_when(first)}",
                "items": [{"category": name, "cents": cents}],
            }
            return ToolResult("get_category_spending", args, data, facts, card)
        facts = [
            f"{c['category']}: {format_cents(c['cents'])} ({c['count']} payments)." for c in cats
        ] or [f"No spending in {_when(first)}."]
        card = {"type": "categories", "title": f"Spending by category, {_when(first)}"}
        card["items"] = [{"category": c["category"], "cents": c["cents"]} for c in cats]
        return ToolResult(
            "get_category_spending",
            args,
            {"month": args["month"], "categories": cats, "total_cents": f["spent_cents"]},
            facts,
            card,
        )

    def compare_monthly_spending(self, month: str | None, previous: str | None) -> ToolResult:
        first = insights.parse_month(month)
        before = insights.parse_month(previous) if previous else insights.shift_month(first, -1)
        a = insights.month_figures(self.db, self.user, self.wallet, before)
        b = insights.month_figures(self.db, self.user, self.wallet, first)
        diff = b["spent_cents"] - a["spent_cents"]
        pct = round(100 * diff / a["spent_cents"]) if a["spent_cents"] else None
        so_far = " so far" if month is None else ""
        direction = "more" if diff > 0 else "less"
        facts = [
            f"{_when(before)}: {format_cents(a['spent_cents'])} spent.",
            f"{_when(first)}{so_far}: {format_cents(b['spent_cents'])} spent.",
        ]
        if diff == 0:
            facts.append("Spending is the same in both months.")
        else:
            change = f" ({abs(pct)}% {direction})" if pct is not None else ""
            facts.append(
                f"{_when(first)} is {format_cents(abs(diff))} {direction} than "
                f"{_when(before)}{change}."
            )
        cats_a = {c["category"]: c["cents"] for c in a["categories"]}
        cats_b = {c["category"]: c["cents"] for c in b["categories"]}
        changes = []
        for name in sorted(set(cats_a) | set(cats_b)):
            delta = cats_b.get(name, 0) - cats_a.get(name, 0)
            changes.append(
                {
                    "category": name,
                    "previous_cents": cats_a.get(name, 0),
                    "current_cents": cats_b.get(name, 0),
                    "change_cents": delta,
                }
            )
        changes.sort(key=lambda c: -abs(c["change_cents"]))
        for c in changes[:3]:
            if c["change_cents"]:
                word = "up" if c["change_cents"] > 0 else "down"
                facts.append(
                    f"{c['category']}: {word} {format_cents(abs(c['change_cents']))} "
                    f"({format_cents(c['previous_cents'])} then "
                    f"{format_cents(c['current_cents'])})."
                )
        data = {
            "previous_month": insights.month_key(before),
            "current_month": insights.month_key(first),
            "previous_cents": a["spent_cents"],
            "current_cents": b["spent_cents"],
            "difference_cents": abs(diff),
            "change_percent": abs(pct) if pct is not None else None,
            "categories": changes,
        }
        card = {
            "type": "compare",
            "title": "Spending by month",
            "items": [
                {"label": _when(before), "cents": a["spent_cents"]},
                {"label": _when(first), "cents": b["spent_cents"]},
            ],
        }
        return ToolResult(
            "compare_monthly_spending",
            {"month": data["current_month"], "previous": data["previous_month"]},
            data,
            facts,
            card,
        )

    def get_largest_transactions(self, n: int, month: str | None, direction: str) -> ToolResult:
        since = until = None
        if month:
            since, until = insights._bounds(insights.parse_month(month))
        items = [
            r
            for r in insights.rows(self.db, self.user, self.wallet, since, until)
            if r.direction == direction and r.status == Status.COMPLETED
        ]
        top = [insights.as_row(r) for r in sorted(items, key=lambda r: -r.amount_cents)[:n]]
        facts = [f"{i}. {self._row_fact(r)}" for i, r in enumerate(top, 1)] or [
            "No completed payments found."
        ]
        title = f"Largest {len(top)} payments" + (" received" if direction == "in" else "")
        return ToolResult(
            "get_largest_transactions",
            {"n": n, "month": month, "direction": direction},
            {"payments": top},
            facts,
            self._transactions_card(title, top),
        )

    def get_failed_transactions(self, limit: int) -> ToolResult:
        items = [
            insights.as_row(r)
            for r in insights.rows(self.db, self.user, self.wallet)
            if r.direction == "out" and r.status in FAILED
        ][:limit]
        facts = []
        for r in items:
            fact = self._row_fact(r)
            if r["failure_reason"]:
                fact += f" Reason: {r['failure_reason']}."
            facts.append(fact)
        return ToolResult(
            "get_failed_transactions",
            {"limit": limit},
            {"payments": items},
            facts or ["None of your payments failed."],
            self._transactions_card("Failed payments", items) if items else None,
        )

    def get_budget_status(self, month: str | None) -> ToolResult:
        first = insights.parse_month(month)
        items = insights.budgets(self.db, self.user, self.wallet, first)
        facts = []
        for b in items:
            state = {
                "over": "over budget",
                "warning": "close to the limit",
                "ok": "within budget",
            }[b["state"]]
            remaining = (
                f"{format_cents(b['remaining_cents'])} left"
                if b["remaining_cents"] >= 0
                else f"{format_cents(-b['remaining_cents'])} over"
            )
            facts.append(
                f"{b['label']}: {format_cents(b['spent_cents'])} of "
                f"{format_cents(b['budget_cents'])} ({b['used_percent']}%), {remaining}, "
                f"{state}. At this pace: {format_cents(b['projected_cents'])} by month end."
            )
        if not items:
            facts = ["No budgets are set. You can add them on the Insights page."]
        return ToolResult(
            "get_budget_status",
            {"month": insights.month_key(first)},
            {"budgets": items},
            facts,
            {"type": "budgets", "items": items} if items else None,
        )

    def get_fraud_alerts(self, days: int) -> ToolResult:
        since = utcnow() - timedelta(days=days)
        found = self.db.execute(
            select(Transaction.id, RiskAssessment)
            .join(RiskAssessment, RiskAssessment.transaction_id == Transaction.id)
            .where(
                Transaction.from_account_id == self.wallet.id,
                RiskAssessment.band != "low",
                Transaction.created_at >= since,
            )
            .order_by(Transaction.id.desc())
            .limit(20)
        ).all()
        items = []
        for txn_id, assessment in found:
            rows = insights.rows(self.db, self.user, self.wallet, only=txn_id)
            if not rows:
                continue
            row = insights.as_row(rows[0])
            # Plain-language reasons only: no model internals.
            row["reasons"] = [r["text"] for r in json.loads(assessment.reasons)][:4]
            row["risk_level"] = assessment.band
            items.append(row)
        facts = []
        for r in items:
            why = "; ".join(r["reasons"]) or "unusual for your account"
            facts.append(f"{self._row_fact(r)} Risk level {r['risk_level']}. Why: {why}.")
        return ToolResult(
            "get_fraud_alerts",
            {"days": days},
            {"payments": items},
            facts or [f"No payments flagged by the security check in the last {days} days."],
            self._transactions_card("Flagged payments", items) if items else None,
        )

    def generate_spending_summary(self, month: str | None) -> ToolResult:
        first = insights.parse_month(month)
        parts = [
            self.get_wallet_balance(),
            self.get_monthly_expenses(month),
            self.get_budget_status(month),
            self.get_largest_transactions(1, insights.month_key(first), "out"),
        ]
        failed = insights.month_figures(self.db, self.user, self.wallet, first)["failed_out"]
        recurring = insights.recurring(self.db, self.user, self.wallet)
        unusual = insights.unusual(self.db, self.user, self.wallet, first)
        facts = [f for p in parts for f in p.facts if f != "No completed payments found."]
        if failed:
            facts.append(f"Failed or cancelled payments in {_when(first)}: {failed}.")
        for r in recurring[:3]:
            facts.append(
                f"Regular payment: about {format_cents(r['typical_cents'])} {r['cadence']} "
                f"to {r['payee']}."
            )
        facts += [u["text"] + "." for u in unusual[:3]]
        data = {p.tool: p.data for p in parts}
        data["failed_count"] = failed
        data["recurring"] = [
            {k: v for k, v in r.items() if k not in ("last_at", "next_expected_at")}
            for r in recurring
        ]
        data["unusual"] = unusual
        card = {
            "type": "summary",
            "title": f"{_when(first)} summary",
            "items": [
                {"label": "Available", "cents": parts[0].data["available_cents"]},
                {"label": "Spent", "cents": parts[1].data["spent_cents"]},
                {"label": "Received", "cents": parts[1].data["income_cents"]},
            ],
            "categories": [
                {"category": c["category"], "cents": c["cents"]}
                for c in parts[1].data["top_categories"]
            ],
        }
        return ToolResult(
            "generate_spending_summary", {"month": insights.month_key(first)}, data, facts, card
        )


AGENT_TOOLS = {
    "transactions": {
        "get_wallet_balance",
        "get_transaction_history",
        "get_transaction_status",
        "get_failed_transactions",
        "get_largest_transactions",
    },
    "analytics": {
        "get_wallet_balance",
        "get_monthly_expenses",
        "get_category_spending",
        "compare_monthly_spending",
        "get_largest_transactions",
        "generate_spending_summary",
    },
    "fraud": {"get_fraud_alerts", "get_transaction_status"},
    "budget": {"get_budget_status", "get_category_spending", "get_monthly_expenses"},
}

MONEY = re.compile(r"\$\s?(\d[\d,]*)(?:\.(\d{1,2}))?")
