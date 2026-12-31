"""PayStream API v1, used by the web app. Every route except register, login and refresh
needs an access token, and every query is scoped to the caller's own wallet."""

from datetime import date
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Db, Wallet, is_admin
from app.api.limits import enforce, ip_of
from app.config import settings
from app.models import Account, AccountKind, Beneficiary, Transaction, TxnKind, User, utcnow
from app.schemas import (
    BeneficiaryIn,
    BeneficiaryOut,
    BeneficiaryPatch,
    LoginIn,
    MeOut,
    PasswordChangeIn,
    PaymentIn,
    PinSetIn,
    ProfileIn,
    RecentPayeeOut,
    RecipientOut,
    RefundIn,
    RegisterIn,
    SummaryOut,
    TimelineEntry,
    TokenOut,
    TopUpIn,
    TransferRequest,
    TxnPage,
    TxnView,
    WalletOut,
)
from app.services import (
    audit,
    auth,
    devices,
    history,
    refunds,
    risk,
    settlement,
    transfers,
    users,
)

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[
    str,
    Header(
        min_length=1,
        max_length=64,
        description="A new random value per payment. Send the same value again when retrying.",
    ),
]
Bank = Annotated[settlement.Bank, Depends(settlement.get_bank)]

# --- sign-in ------------------------------------------------------------------

REFRESH_COOKIE = "ps_refresh"
REFRESH_PATH = "/api/v1/auth"
SESSION_HINT = "ps_has_session"


def _sign_in(db: Db, response: Response, user, family: str | None = None) -> TokenOut:
    token, family = auth.issue_session(db, user.id, family)
    _set_refresh_cookie(response, token)
    return _tokens(db, user, family)


def _tokens(db: Db, user, sid: str) -> TokenOut:
    return TokenOut(
        access_token=auth.create_access_token(user, sid),
        expires_in=settings.access_token_minutes * 60,
        user=users.me_out(user, users.wallet_of(db, user)),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    max_age = settings.refresh_token_days * 86400
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=max_age,
        path=REFRESH_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    # Holds no secret: it only tells the web app a session may exist, so a first-time
    # visitor's page doesn't make a refresh call that can only fail.
    response.set_cookie(
        SESSION_HINT,
        "1",
        max_age=max_age,
        path="/",
        secure=settings.cookie_secure,
        samesite="strict",
    )


def _clear_cookies(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    response.delete_cookie(SESSION_HINT, path="/")


def _same_site_request(request: Request) -> None:
    # Defence in depth beside the SameSite=Strict cookie: browsers send this custom
    # header only from PayStream's own pages, since another site would need a CORS
    # preflight that PayStream never grants.
    if request.headers.get("x-requested-with") != "paystream-web":
        raise HTTPException(403, "Missing X-Requested-With: paystream-web header.")


@router.post("/auth/register", response_model=TokenOut, status_code=201, tags=["Sign-in"])
def register(body: RegisterIn, request: Request, response: Response, db: Db):
    enforce("register", ip_of(request))
    user, _ = users.register(db, body)
    audit.record(db, "auth.register", actor_user_id=user.id, request=request)
    return _sign_in(db, response, user)


@router.post("/auth/login", response_model=TokenOut, tags=["Sign-in"])
def login(body: LoginIn, request: Request, response: Response, db: Db):
    email = str(body.email).strip().lower()
    enforce("login", ip_of(request), email)
    try:
        user = auth.authenticate(db, email, body.password)
    except HTTPException as exc:
        db.rollback()
        known = db.scalar(select(User.id).where(User.email == email))
        audit.record(
            db,
            "auth.login",
            "locked" if exc.status_code == 429 else "failed",
            actor_user_id=known,
            request=request,
        )
        db.commit()
        raise
    audit.record(db, "auth.login", actor_user_id=user.id, request=request)
    return _sign_in(db, response, user)


@router.post("/auth/refresh", response_model=TokenOut, tags=["Sign-in"])
def refresh(
    request: Request,
    response: Response,
    db: Db,
    ps_refresh: Annotated[str | None, Cookie()] = None,
):
    _same_site_request(request)
    enforce("refresh", ip_of(request))
    if not ps_refresh:
        raise HTTPException(401, "Sign in to continue.")
    user, token, family = auth.rotate_refresh_token(db, ps_refresh)
    _set_refresh_cookie(response, token)
    return _tokens(db, user, family)


@router.post("/auth/logout", status_code=204, tags=["Sign-in"])
def logout(
    request: Request,
    response: Response,
    db: Db,
    ps_refresh: Annotated[str | None, Cookie()] = None,
):
    _same_site_request(request)
    if ps_refresh:
        ended = auth.revoke_refresh_token(db, ps_refresh)
        if ended:
            family, user_id = ended
            audit.record(
                db,
                "auth.logout",
                actor_user_id=user_id,
                request=request,
                details={"session": family[:8]},
            )
            db.commit()
    _clear_cookies(response)


# --- profile ------------------------------------------------------------------


@router.get("/me", response_model=MeOut, tags=["Profile"])
def me(user: CurrentUser, wallet: Wallet):
    return users.me_out(user, wallet)


@router.patch("/me", response_model=MeOut, tags=["Profile"])
def update_me(body: ProfileIn, db: Db, user: CurrentUser, wallet: Wallet):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    if body.full_name:
        wallet.owner = body.full_name  # the name payers see
    db.commit()
    return users.me_out(user, wallet)


@router.post("/me/password", response_model=TokenOut, tags=["Profile"])
def change_password(
    body: PasswordChangeIn, request: Request, response: Response, db: Db, user: CurrentUser
):
    if not auth.verify_secret(user.password_hash, body.current_password):
        audit.record(
            db, "profile.password_change", "denied", actor_user_id=user.id, request=request
        )
        db.commit()
        raise HTTPException(403, "Your current password is incorrect.")
    user.password_hash = auth.hash_secret(body.new_password)
    audit.record(db, "profile.password_change", actor_user_id=user.id, request=request)
    db.commit()
    auth.revoke_all(db, user.id)  # signs out every device, this one included
    return _sign_in(db, response, user)  # then signs this one back in


@router.put("/me/pin", status_code=204, tags=["Profile"])
def set_pin(body: PinSetIn, request: Request, db: Db, user: CurrentUser):
    if not auth.verify_secret(user.password_hash, body.password):
        audit.record(db, "profile.pin_change", "denied", actor_user_id=user.id, request=request)
        db.commit()
        raise HTTPException(403, "Your password is incorrect.")
    audit.record(db, "profile.pin_change", actor_user_id=user.id, request=request)
    auth.set_pin(db, user, body.pin)


# --- wallet -------------------------------------------------------------------


@router.get("/wallet", response_model=WalletOut, tags=["Wallet"])
def wallet(wallet: Wallet):
    return WalletOut(
        account_id=wallet.id,
        handle=wallet.handle,
        display_name=wallet.owner,
        balance_cents=wallet.balance_cents,
        held_cents=wallet.reserved_cents,
    )


@router.get("/wallet/summary", response_model=SummaryOut, tags=["Wallet"])
def wallet_summary(db: Db, wallet: Wallet):
    """Dashboard figures. Cached for a few seconds; any change to this wallet's money or
    payments invalidates it at once."""
    return history.cached_summary(db, wallet)


def _reserve_account(db: Db) -> Account:
    reserve = db.scalar(select(Account).where(Account.kind == AccountKind.SYSTEM).limit(1))
    if reserve is None:
        raise HTTPException(503, "Demo funds are not set up on this server.")
    return reserve


@router.post("/wallet/top-up", response_model=TxnView, status_code=201, tags=["Wallet"])
def top_up(
    body: TopUpIn,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
):
    enforce("top_up", user.id)
    if body.amount_cents > settings.demo_topup_max_cents:
        limit = history.format_cents(settings.demo_topup_max_cents)
        raise HTTPException(422, f"Add at most {limit} of demo funds at a time.")
    req = TransferRequest(
        from_account_id=_reserve_account(db).id,
        to_account_id=wallet.id,
        amount_cents=body.amount_cents,
    )
    try:
        txn, replayed = transfers.top_up(db, idempotency_key, req)
    except HTTPException as exc:
        if exc.detail == "insufficient funds":
            raise HTTPException(503, "The demo reserve is empty.") from exc
        raise
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        audit.record(
            db,
            "wallet.top_up",
            actor_user_id=user.id,
            target_type="transaction",
            target_id=txn.id,
            request=request,
            details={"amount_cents": txn.amount_cents},
        )
        db.commit()
    return history.get_view(db, txn.id, wallet.id)


# --- payments -----------------------------------------------------------------


def _payee(db: Db, handle: str) -> Account:
    account = db.scalar(select(Account).where(Account.handle == handle))
    if account is None or account.kind == AccountKind.SYSTEM:
        raise HTTPException(404, f"No PayStream wallet has the handle @{handle}.")
    return account


@router.get("/recipients/{handle}", response_model=RecipientOut, tags=["Payments"])
def find_recipient(handle: str, db: Db, wallet: Wallet):
    account = _payee(db, handle.strip().lower().removeprefix("@"))
    return RecipientOut(
        handle=account.handle,
        display_name=account.owner,
        kind=account.kind,
        is_self=account.id == wallet.id,
    )


@router.post("/payments", response_model=TxnView, status_code=201, tags=["Payments"])
def pay(
    body: PaymentIn,
    request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
    bank: Bank,
):
    enforce("payment", user.id)
    payee = _payee(db, body.to_handle)
    if payee.id == wallet.id:
        raise HTTPException(422, "You can't send money to yourself.")
    _check_pin(db, user, body.pin, request, "payment")
    req = TransferRequest(
        from_account_id=wallet.id, to_account_id=payee.id, amount_cents=body.amount_cents
    )
    try:
        txn, replayed = transfers.submit(
            db,
            idempotency_key,
            req,
            bank,
            body.description,
            device_id=devices.fingerprint(request),
        )
    except HTTPException as exc:
        if exc.detail == "insufficient funds":
            raise HTTPException(422, "Your balance is too low for this payment.") from exc
        raise
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        audit.record(
            db,
            "payment.submit",
            actor_user_id=user.id,
            target_type="transaction",
            target_id=txn.id,
            request=request,
            details={
                "amount_cents": txn.amount_cents,
                "status": txn.status,
                "risk_score": txn.risk_score,
            },
        )
        saved = db.scalar(
            select(Beneficiary).where(
                Beneficiary.user_id == user.id, Beneficiary.account_id == payee.id
            )
        )
        if saved is not None:
            saved.last_used_at = utcnow()
    view = history.get_view(db, txn.id, wallet.id)
    db.commit()
    return view


def _own_held_payment(db: Db, txn_id: int, wallet: Account) -> Transaction:
    txn = db.get(Transaction, txn_id)
    if txn is None or txn.from_account_id != wallet.id:
        raise HTTPException(404, "Transaction not found.")
    return txn


@router.post("/transactions/{txn_id}/confirm", response_model=TxnView, tags=["Payments"])
def confirm_payment(
    txn_id: int,
    body: RefundIn,
    request: Request,
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
    bank: Bank,
):
    """Confirms that a payment held by the security check was really you. Needs your PIN."""
    enforce("payment", user.id)
    _own_held_payment(db, txn_id, wallet)
    _check_pin(db, user, body.pin, request, "payment.confirm")
    txn = risk.confirm_by_payer(db, txn_id, user, bank)
    audit.record(
        db,
        "payment.confirmed",
        actor_user_id=user.id,
        target_type="transaction",
        target_id=txn.id,
        request=request,
        details={"status": txn.status},
    )
    db.commit()
    return history.get_view(db, txn.id, wallet.id)


@router.post("/transactions/{txn_id}/cancel", response_model=TxnView, tags=["Payments"])
def cancel_payment(txn_id: int, request: Request, db: Db, user: CurrentUser, wallet: Wallet):
    """Cancels a payment that the security check is holding. The money comes back."""
    _own_held_payment(db, txn_id, wallet)
    txn = risk.cancel_by_payer(db, txn_id, user)
    audit.record(
        db,
        "payment.cancelled",
        actor_user_id=user.id,
        target_type="transaction",
        target_id=txn.id,
        request=request,
    )
    db.commit()
    return history.get_view(db, txn.id, wallet.id)


def _check_pin(db: Db, user, pin: str, request: Request, purpose: str) -> None:
    try:
        auth.check_pin(db, user, pin)
    except HTTPException as exc:
        if exc.status_code in (403, 429):
            db.rollback()
            audit.record(
                db,
                f"{purpose}.pin_rejected",
                "locked" if exc.status_code == 429 else "denied",
                actor_user_id=user.id,
                request=request,
            )
            db.commit()
        raise


# --- transactions -------------------------------------------------------------


def history_filter(
    q: Annotated[str | None, Query(max_length=100)] = None,
    direction: Literal["in", "out"] | None = None,
    status: Literal[
        "COMPLETED",
        "PENDING",
        "PROCESSING",
        "UNKNOWN",
        "FAILED",
        "REVERSED",
        "CANCELLED",
        "REFUND_PENDING",
        "REFUNDED",
    ]
    | None = None,
    kind: Literal["TRANSFER", "TOP_UP", "PAYOUT"] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_cents: Annotated[int | None, Query(ge=0)] = None,
    max_cents: Annotated[int | None, Query(ge=0)] = None,
    sort: Literal["date", "amount"] = "date",
    order: Literal["asc", "desc"] = "desc",
) -> history.HistoryFilter:
    return history.HistoryFilter(
        q, direction, status, kind, date_from, date_to, min_cents, max_cents, sort, order
    )


Filter = Annotated[history.HistoryFilter, Depends(history_filter)]


@router.get("/transactions", response_model=TxnPage, tags=["Transactions"])
def list_transactions(
    db: Db,
    wallet: Wallet,
    f: Filter,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return history.page(db, wallet.id, f, page, page_size)


@router.get(
    "/transactions/export.csv",
    tags=["Transactions"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_transactions(db: Db, wallet: Wallet, f: Filter):
    name = f"paystream-transactions-{utcnow():%Y%m%d}.csv"
    return StreamingResponse(
        history.csv_rows(db, wallet.id, f),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _visible(db: Db, txn_id: int, user, wallet: Account) -> TxnView:
    view = history.get_view(db, txn_id, wallet.id, admin=is_admin(user))
    if view is None:  # 404, not 403: don't reveal that another user's transaction exists
        raise HTTPException(404, "Transaction not found.")
    return view


@router.get("/transactions/{txn_id}", response_model=TxnView, tags=["Transactions"])
def get_transaction(txn_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    return _visible(db, txn_id, user, wallet)


@router.get(
    "/transactions/{txn_id}/timeline", response_model=list[TimelineEntry], tags=["Transactions"]
)
def get_timeline(txn_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    """Every status the payment went through, with the reason, oldest first."""
    view = _visible(db, txn_id, user, wallet)
    admin = is_admin(user)
    payee_view = not admin and view.direction == "in"
    return history.timeline(db, txn_id, user.id, admin=admin, payee_view=payee_view)


@router.post("/transactions/{txn_id}/refund", response_model=TxnView, tags=["Transactions"])
def refund(
    txn_id: int, body: RefundIn, request: Request, db: Db, user: CurrentUser, wallet: Wallet
):
    """Gives a completed payment you received back to the person who sent it."""
    enforce("refund", user.id)
    _visible(db, txn_id, user, wallet)  # 404 for strangers
    _check_pin(db, user, body.pin, request, "refund")
    txn = refunds.request(db, txn_id, wallet.id, user.id)
    audit.record(
        db,
        "payment.refund",
        actor_user_id=user.id,
        target_type="transaction",
        target_id=txn.id,
        request=request,
        details={"amount_cents": txn.amount_cents, "status": txn.status},
    )
    db.commit()
    return history.get_view(db, txn.id, wallet.id)


@router.get(
    "/transactions/{txn_id}/receipt.pdf",
    tags=["Transactions"],
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def receipt(txn_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    view = _visible(db, txn_id, user, wallet)
    return Response(
        history.receipt_pdf(view),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="paystream-{view.reference}.pdf"'},
    )


# --- beneficiaries ------------------------------------------------------------


def _beneficiary_out(b: Beneficiary, account: Account) -> BeneficiaryOut:
    return BeneficiaryOut(
        id=b.id,
        handle=account.handle,
        display_name=account.owner,
        nickname=b.nickname,
        created_at=b.created_at,
        last_used_at=b.last_used_at,
    )


def _own_beneficiary(db: Db, beneficiary_id: int, user) -> Beneficiary:
    b = db.get(Beneficiary, beneficiary_id)
    if b is None or b.user_id != user.id:
        raise HTTPException(404, "Beneficiary not found.")
    return b


@router.get("/beneficiaries", response_model=list[BeneficiaryOut], tags=["Beneficiaries"])
def list_beneficiaries(db: Db, user: CurrentUser):
    rows = db.execute(
        select(Beneficiary, Account)
        .join(Account, Beneficiary.account_id == Account.id)
        .where(Beneficiary.user_id == user.id)
        .order_by(Beneficiary.last_used_at.desc().nulls_last(), Beneficiary.nickname)
    ).all()
    return [_beneficiary_out(b, a) for b, a in rows]


@router.post(
    "/beneficiaries", response_model=BeneficiaryOut, status_code=201, tags=["Beneficiaries"]
)
def add_beneficiary(body: BeneficiaryIn, db: Db, user: CurrentUser, wallet: Wallet):
    payee = _payee(db, body.handle)
    if payee.id == wallet.id:
        raise HTTPException(422, "You can't add yourself as a beneficiary.")
    b = Beneficiary(
        user_id=user.id,
        account_id=payee.id,
        nickname=body.nickname or payee.owner,
        # Saving someone you've already paid keeps them at the top of the list.
        last_used_at=history.last_paid_at(db, wallet.id, payee.id),
    )
    db.add(b)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, f"@{payee.handle} is already a beneficiary.") from exc
    return _beneficiary_out(b, payee)


@router.patch(
    "/beneficiaries/{beneficiary_id}", response_model=BeneficiaryOut, tags=["Beneficiaries"]
)
def rename_beneficiary(beneficiary_id: int, body: BeneficiaryPatch, db: Db, user: CurrentUser):
    b = _own_beneficiary(db, beneficiary_id, user)
    b.nickname = body.nickname
    db.commit()
    return _beneficiary_out(b, db.get(Account, b.account_id))


@router.delete("/beneficiaries/{beneficiary_id}", status_code=204, tags=["Beneficiaries"])
def remove_beneficiary(beneficiary_id: int, db: Db, user: CurrentUser):
    db.delete(_own_beneficiary(db, beneficiary_id, user))
    db.commit()


@router.get("/payees/recent", response_model=list[RecentPayeeOut], tags=["Beneficiaries"])
def recent_payees(db: Db, wallet: Wallet):
    rows = db.execute(
        select(Transaction.to_account_id, Transaction.created_at)
        .where(Transaction.from_account_id == wallet.id, Transaction.kind == TxnKind.TRANSFER)
        .order_by(Transaction.id.desc())
        .limit(50)
    ).all()
    latest: dict[int, object] = {}
    for account_id, created in rows:
        latest.setdefault(account_id, created)
        if len(latest) == 6:
            break
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.id.in_(latest)))}
    return [
        RecentPayeeOut(handle=accounts[i].handle, display_name=accounts[i].owner, last_paid_at=t)
        for i, t in latest.items()
        if accounts[i].handle
    ]
