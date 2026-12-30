"""Balance history, activity, the health score and savings goals for the signed-in user."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, Db, Wallet
from app.models import SavingsGoal
from app.services import wealth

router = APIRouter(prefix="/api/v1", tags=["Insights"])
MAX_GOALS = 10


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=40, pattern=r"\S")
    target_cents: int = Field(gt=0, le=1_000_000_000)
    target_date: date


@router.get("/wallet/history")
def balance_history(
    db: Db,
    wallet: Wallet,
    span: Annotated[Literal["1d", "1w", "1m", "3m", "1y"], Query(alias="range")] = "1m",
):
    """The available balance over time, worked back from today's through your payments."""
    return wealth.balance_history(db, wallet, span)


@router.get("/wallet/activity")
def activity(db: Db, wallet: Wallet, weeks: Annotated[int, Query(ge=1, le=53)] = 20):
    """How many payments you sent and received each day."""
    return wealth.activity(db, wallet, weeks)


@router.get("/wallet/health")
def health(db: Db, user: CurrentUser, wallet: Wallet):
    """A 0 to 100 score with the measured parts behind it. Null before any payments."""
    return wealth.health(db, user, wallet)


@router.get("/goals")
def goals(db: Db, user: CurrentUser, wallet: Wallet):
    return wealth.goals(db, user, wallet)


@router.post("/goals", status_code=201)
def add_goal(body: GoalIn, db: Db, user: CurrentUser, wallet: Wallet):
    """Sets a target. Progress is money in minus money out from now on; no money moves."""
    if not wealth.valid_target_date(body.target_date):
        raise HTTPException(422, "Pick a date after today, within ten years.")
    count = db.scalar(
        select(func.count()).select_from(SavingsGoal).where(SavingsGoal.user_id == user.id)
    )
    if count >= MAX_GOALS:
        raise HTTPException(409, f"You can have up to {MAX_GOALS} goals. Remove one first.")
    db.add(
        SavingsGoal(
            user_id=user.id,
            name=body.name.strip(),
            target_cents=body.target_cents,
            target_date=body.target_date,
        )
    )
    db.commit()
    return wealth.goals(db, user, wallet)


@router.delete("/goals/{goal_id}", status_code=204)
def remove_goal(goal_id: int, db: Db, user: CurrentUser):
    goal = db.scalar(
        select(SavingsGoal).where(SavingsGoal.id == goal_id, SavingsGoal.user_id == user.id)
    )
    if goal is None:
        raise HTTPException(404, "Goal not found.")
    db.delete(goal)
    db.commit()
