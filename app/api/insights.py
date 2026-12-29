"""Money insights for the signed-in user: categories, budgets, trends, recurring payments
and unusual spending. Each user only ever sees and changes their own."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, Db, Wallet
from app.models import Budget
from app.services import insights

router = APIRouter(prefix="/api/v1", tags=["Insights"])

Month = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$", description="2026-12")]


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=32)


class TxnCategoryIn(BaseModel):
    category: str = Field(min_length=1, max_length=32)
    # Also file every later payment to the same payee under it.
    apply_to_payee: bool = False


class BudgetIn(BaseModel):
    category: str = Field(min_length=1, max_length=32, description='"*" for all spending')
    amount_cents: int = Field(gt=0, le=100_000_000)


def _figures(figures: dict) -> dict:
    out = {k: v for k, v in figures.items() if k != "rows"}
    out["largest"] = [
        insights.as_row(r)
        for r in sorted(
            (r for r in figures["rows"] if r.direction == "out" and r.status == "COMPLETED"),
            key=lambda r: -r.amount_cents,
        )[:5]
    ]
    return out


@router.get("/insights")
def overview(db: Db, user: CurrentUser, wallet: Wallet, month: Month = None):
    """The month's spending and income by category, six months of trend, budgets,
    recurring payments and anything unusual."""
    first = insights.parse_month(month)
    return {
        **_figures(insights.month_figures(db, user, wallet, first)),
        "series": insights.series(db, user, wallet, 6),
        "budgets": insights.budgets(db, user, wallet, first),
        "recurring": insights.recurring(db, user, wallet),
        "unusual": insights.unusual(db, user, wallet, first),
    }


@router.get("/categories")
def categories(db: Db, user: CurrentUser):
    own = insights.category_names(db, user)
    return {
        "categories": own,
        "custom": [c for c in own if c not in insights.DEFAULT_CATEGORIES],
    }


@router.post("/categories", status_code=201)
def add_category(body: CategoryIn, db: Db, user: CurrentUser):
    name = insights.add_category(db, user, body.name)
    db.commit()
    return {"name": name}


@router.delete("/categories/{name}", status_code=204)
def remove_category(name: str, db: Db, user: CurrentUser):
    insights.remove_category(db, user, name)
    db.commit()


@router.get("/transactions/{txn_id}/category")
def get_category(txn_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    category = insights.category_of(db, user, wallet, txn_id)
    if category is None:
        raise HTTPException(404, "Transaction not found.")
    return {"category": category, "options": insights.category_names(db, user)}


@router.put("/transactions/{txn_id}/category")
def set_category(txn_id: int, body: TxnCategoryIn, db: Db, user: CurrentUser, wallet: Wallet):
    category = insights.set_category(db, user, wallet, txn_id, body.category, body.apply_to_payee)
    db.commit()
    return {"category": category}


@router.get("/budgets")
def budgets(db: Db, user: CurrentUser, wallet: Wallet, month: Month = None):
    return insights.budgets(db, user, wallet, insights.parse_month(month))


@router.put("/budgets")
def set_budget(body: BudgetIn, db: Db, user: CurrentUser, wallet: Wallet):
    """Creates or changes the monthly budget for a category ("*" for all spending)."""
    insights.set_budget(db, user, body.category, body.amount_cents)
    db.commit()
    return insights.budgets(db, user, wallet)


@router.delete("/budgets/{budget_id}", status_code=204)
def remove_budget(budget_id: int, db: Db, user: CurrentUser):
    budget = db.scalar(select(Budget).where(Budget.id == budget_id, Budget.user_id == user.id))
    if budget is None:
        raise HTTPException(404, "Budget not found.")
    db.delete(budget)
    db.commit()
