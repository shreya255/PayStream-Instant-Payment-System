"""Administration of people and businesses: the overview, finding users, suspending and
reinstating accounts and merchants. Every change needs a reason and is audited."""

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import distinct, func, or_, select

from app.api.deps import Admin, Db
from app.api.limits import enforce
from app.models import (
    Account,
    AccountKind,
    DeliveryStatus,
    Merchant,
    MerchantStatus,
    Role,
    Status,
    Transaction,
    TxnKind,
    User,
    WebhookDelivery,
    utcnow,
)
from app.realtime import hub
from app.schemas import UtcDatetime
from app.services import audit, auth, settlement
from app.services.history import FAILED_STATES, HELD_STATES

router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
Reason = Annotated[str, StringConstraints(min_length=5, max_length=200, strip_whitespace=True)]


class ReasonIn(BaseModel):
    reason: Reason


class OverviewOut(BaseModel):
    users: int
    suspended_users: int
    wallets: int
    active_wallets: int  # took part in a completed payment in the last 30 days
    volume_cents: int
    completed: int
    failed: int
    pending: int
    refunded: int
    fraud_alerts: int
    fraud_waiting: int
    merchants: int
    suspended_merchants: int
    webhooks_failed: int
    reconciliation: dict[str, int]


class UserRow(BaseModel):
    id: int
    email: str
    full_name: str
    handle: str | None
    role: str
    balance_cents: int
    held_cents: int
    created_at: UtcDatetime
    suspended_at: UtcDatetime | None
    suspended_reason: str | None
    can_suspend: bool


class UserPage(BaseModel):
    items: list[UserRow]
    total: int
    page: int
    page_size: int


class MerchantRow(BaseModel):
    id: str
    name: str
    handle: str
    category: str | None
    owner_email: str
    status: str
    balance_cents: int
    sales: int
    sales_cents: int
    created_at: UtcDatetime


@router.get("/overview", response_model=OverviewOut)
def overview(db: Db, admin: Admin):
    """Platform totals, counted from the database now. Demo-fund top-ups and merchant
    settlements are not payments, so volume and counts leave them out."""

    def count(model, *conds) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*conds))

    transfer = Transaction.kind == TxnKind.TRANSFER
    by_status = {
        status: (n, cents)
        for status, n, cents in db.execute(
            select(Transaction.status, func.count(), func.sum(Transaction.amount_cents))
            .where(transfer)
            .group_by(Transaction.status)
        )
    }

    def total(*statuses) -> int:
        return sum(by_status.get(s, (0, 0))[0] for s in statuses)

    recent = (
        transfer,
        Transaction.status == Status.COMPLETED,
        Transaction.created_at >= utcnow() - timedelta(days=30),
    )
    active = (
        select(Transaction.from_account_id)
        .where(*recent)
        .union(select(Transaction.to_account_id).where(*recent))
    )
    return OverviewOut(
        users=count(User),
        suspended_users=count(User, User.suspended_at.is_not(None)),
        wallets=count(Account, Account.kind != AccountKind.SYSTEM),
        active_wallets=db.scalar(select(func.count()).select_from(active.subquery())),
        volume_cents=by_status.get(Status.COMPLETED, (0, 0))[1],
        completed=total(Status.COMPLETED),
        failed=total(*FAILED_STATES),
        pending=total(*HELD_STATES),
        refunded=total(Status.REFUND_PENDING, Status.REFUNDED),
        fraud_alerts=count(Transaction, Transaction.fraud_flagged),
        fraud_waiting=total(Status.ON_HOLD),
        merchants=count(Merchant),
        suspended_merchants=count(Merchant, Merchant.status == MerchantStatus.SUSPENDED),
        webhooks_failed=count(WebhookDelivery, WebhookDelivery.status == DeliveryStatus.FAILED),
        reconciliation=settlement.held_summary(db),
    )


# --- people -------------------------------------------------------------------------


def _user_row(user: User, wallet: Account | None, admin: User) -> UserRow:
    return UserRow(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        handle=wallet.handle if wallet else None,
        role=user.role,
        balance_cents=wallet.balance_cents if wallet else 0,
        held_cents=wallet.reserved_cents if wallet else 0,
        created_at=user.created_at,
        suspended_at=user.suspended_at,
        suspended_reason=user.suspended_reason,
        can_suspend=user.role != Role.ADMIN and user.id != admin.id,
    )


@router.get("/users", response_model=UserPage)
def list_users(
    db: Db,
    admin: Admin,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Literal["active", "suspended"] | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    query = select(User, Account).outerjoin(Account, Account.user_id == User.id)
    if q and (text := q.strip().lower()):
        query = query.where(
            or_(
                func.lower(User.email).contains(text, autoescape=True),
                func.lower(User.full_name).contains(text, autoescape=True),
                func.lower(Account.handle).contains(text.removeprefix("@"), autoescape=True),
            )
        )
    if status:
        suspended = User.suspended_at.is_not(None)
        query = query.where(suspended if status == "suspended" else ~suspended)
    total = db.scalar(
        select(func.count(distinct(User.id)))
        .select_from(User)
        .where(User.id.in_(query.with_only_columns(User.id)))
    )
    rows = db.execute(
        query.order_by(User.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return UserPage(
        items=[_user_row(u, a, admin) for u, a in rows], total=total, page=page, page_size=page_size
    )


def _target(db: Db, user_id: int, admin: User) -> User:
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(404, "User not found.")
    if user.role == Role.ADMIN or user.id == admin.id:
        # Otherwise one stolen admin session could lock every other administrator out.
        raise HTTPException(403, "Administrators can't be suspended here.")
    return user


def _done(db: Db, user: User, admin: User) -> UserRow:
    return _user_row(user, db.scalar(select(Account).where(Account.user_id == user.id)), admin)


@router.post("/users/{user_id}/suspend", response_model=UserRow)
def suspend_user(user_id: int, body: ReasonIn, request: Request, db: Db, admin: Admin):
    """Signs them out everywhere and stops payments from and to them. Money already held
    by a security check goes back to them; payments at the bank still finish."""
    enforce("fraud_decision", admin.id)
    user = _target(db, user_id, admin)
    if user.suspended_at is None:
        user.suspended_at, user.suspended_reason = utcnow(), body.reason
        audit.record(
            db,
            "admin.user_suspend",
            actor_user_id=admin.id,
            target_type="user",
            target_id=user_id,
            request=request,
            details={"reason": body.reason},
        )
    db.commit()
    auth.revoke_all(db, user_id)
    hub.end_sessions(user_id)
    return _done(db, user, admin)


@router.post("/users/{user_id}/reinstate", response_model=UserRow)
def reinstate_user(user_id: int, body: ReasonIn, request: Request, db: Db, admin: Admin):
    user = _target(db, user_id, admin)
    if user.suspended_at is not None:
        user.suspended_at = user.suspended_reason = None
        audit.record(
            db,
            "admin.user_reinstate",
            actor_user_id=admin.id,
            target_type="user",
            target_id=user_id,
            request=request,
            details={"reason": body.reason},
        )
    db.commit()
    return _done(db, user, admin)


# --- businesses -----------------------------------------------------------------------


def _merchant_rows(db: Db, only: int | None = None) -> list[MerchantRow]:
    query = (
        select(Merchant, Account, User.email)
        .join(Account, Account.id == Merchant.account_id)
        .join(User, User.id == Merchant.user_id)
        .order_by(Merchant.id.desc())
        .limit(200)
    )
    if only is not None:
        query = query.where(Merchant.id == only)
    rows = db.execute(query).all()
    sales = {
        account_id: (n, cents)
        for account_id, n, cents in db.execute(
            select(Transaction.to_account_id, func.count(), func.sum(Transaction.amount_cents))
            .where(
                Transaction.to_account_id.in_([a.id for _, a, _ in rows]),
                Transaction.kind == TxnKind.TRANSFER,
                Transaction.status == Status.COMPLETED,
            )
            .group_by(Transaction.to_account_id)
        )
    }
    return [
        MerchantRow(
            id=m.public_id,
            name=a.owner,
            handle=a.handle,
            category=a.merchant_category,
            owner_email=email,
            status=m.status,
            balance_cents=a.balance_cents,
            sales=sales.get(a.id, (0, 0))[0],
            sales_cents=sales.get(a.id, (0, 0))[1],
            created_at=m.created_at,
        )
        for m, a, email in rows
    ]


@router.get("/merchants", response_model=list[MerchantRow])
def list_merchants(db: Db, admin: Admin):
    return _merchant_rows(db)


@router.post("/merchants/{merchant_id}/{action}", response_model=MerchantRow)
def set_merchant(
    merchant_id: str,
    action: Literal["suspend", "reinstate"],
    body: ReasonIn,
    request: Request,
    db: Db,
    admin: Admin,
):
    """A suspended business takes no payments, its keys stop working, and its money stays
    in its wallet. Refunds to customers still work."""
    m = db.scalar(select(Merchant).where(Merchant.public_id == merchant_id).with_for_update())
    if m is None:
        raise HTTPException(404, "Business not found.")
    m.status = MerchantStatus.SUSPENDED if action == "suspend" else MerchantStatus.ACTIVE
    audit.record(
        db,
        f"admin.merchant_{action}",
        actor_user_id=admin.id,
        target_type="merchant",
        target_id=merchant_id,
        request=request,
        details={"reason": body.reason},
    )
    db.commit()
    return _merchant_rows(db, m.id)[0]
