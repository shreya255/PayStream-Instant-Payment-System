import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Account, AccountKind, Role, User
from app.schemas import HANDLE_RE, RESERVED_HANDLES, MeOut, RegisterIn
from app.services.auth import hash_secret


def wallet_of(db: Session, user: User) -> Account:
    account = db.scalar(select(Account).where(Account.user_id == user.id))
    if account is None:  # every user gets a wallet at registration
        raise HTTPException(500, "wallet missing for user")
    return account


def me_out(user: User, account: Account) -> MeOut:
    return MeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        handle=account.handle,
        account_id=account.id,
        has_pin=user.pin_hash is not None,
        theme=user.theme,
        notify_payments=user.notify_payments,
        notify_security=user.notify_security,
        notify_product=user.notify_product,
        created_at=user.created_at,
    )


def handle_taken(db: Session, handle: str) -> bool:
    return db.scalar(select(Account.id).where(Account.handle == handle)) is not None


def suggest_handle(db: Session, email: str) -> str:
    base = re.sub(r"[^a-z0-9._-]", "", email.split("@")[0].lower()).strip("._-")[:24]
    if len(base) < 3:
        base = (base + "user")[:24]
    if base in RESERVED_HANDLES:
        base = f"{base}-1"
    candidate, n = base, 1
    while not HANDLE_RE.fullmatch(candidate) or handle_taken(db, candidate):
        n += 1
        candidate = f"{base}{n}"
    return candidate


def register(db: Session, data: RegisterIn, role: Role = Role.USER) -> tuple[User, Account]:
    email = str(data.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    handle = data.handle or suggest_handle(db, email)
    if handle_taken(db, handle):
        raise HTTPException(409, f"The handle @{handle} is taken. Choose another.")

    user = User(
        email=email,
        full_name=data.full_name,
        password_hash=hash_secret(data.password),
        role=role,
    )
    db.add(user)
    db.flush()
    account = Account(
        owner=data.full_name,
        balance_cents=0,
        user_id=user.id,
        handle=handle,
        kind=AccountKind.PERSONAL,
    )
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:  # a concurrent sign-up took the email or handle
        db.rollback()
        raise HTTPException(409, "That email or handle was just taken. Try again.") from exc
    return user, account
