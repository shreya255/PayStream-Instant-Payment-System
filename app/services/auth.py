"""Passwords, PINs, access tokens and refresh tokens."""

import hashlib
import secrets
from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import RefreshToken, User, utcnow

_hasher = PasswordHasher()
# Verified against when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not-a-real-password")
ALGORITHM = "HS256"


# --- secrets ----------------------------------------------------------------


def hash_secret(secret: str) -> str:
    return _hasher.hash(secret)


def verify_secret(secret_hash: str | None, secret: str) -> bool:
    try:
        return _hasher.verify(secret_hash or _DUMMY_HASH, secret) and secret_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _locked(until: datetime | None) -> int:
    """Minutes left on a lock, or 0."""
    if until is None or until <= utcnow():
        return 0
    return max(1, int((until - utcnow()).total_seconds() // 60) + 1)


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is not None and (minutes := _locked(user.login_locked_until)):
        raise HTTPException(429, f"Too many failed sign-ins. Try again in {minutes} minutes.")
    if not verify_secret(user.password_hash if user else None, password) or user is None:
        if user is not None:
            user.login_failed_attempts += 1
            if user.login_failed_attempts >= settings.login_max_attempts:
                user.login_failed_attempts = 0
                user.login_locked_until = utcnow() + timedelta(minutes=settings.login_lock_minutes)
            db.commit()
        raise HTTPException(401, "Email or password is incorrect.")
    user.login_failed_attempts = 0
    user.login_locked_until = None
    db.commit()
    return user


def check_pin(db: Session, user: User, pin: str) -> None:
    """Raises unless the PIN is right. Counts wrong PINs and locks after too many."""
    if user.pin_hash is None:
        raise HTTPException(409, "Set a transaction PIN in Settings before sending money.")
    if minutes := _locked(user.pin_locked_until):
        raise HTTPException(429, f"Too many wrong PINs. Try again in {minutes} minutes.")
    if verify_secret(user.pin_hash, pin):
        if user.pin_failed_attempts:
            user.pin_failed_attempts = 0
            db.commit()
        return
    user.pin_failed_attempts += 1
    left = settings.pin_max_attempts - user.pin_failed_attempts
    if left <= 0:
        user.pin_failed_attempts = 0
        user.pin_locked_until = utcnow() + timedelta(minutes=settings.pin_lock_minutes)
        db.commit()
        raise HTTPException(
            429, f"Too many wrong PINs. Try again in {settings.pin_lock_minutes} minutes."
        )
    db.commit()
    raise HTTPException(403, f"Incorrect PIN. {left} {'try' if left == 1 else 'tries'} left.")


def set_pin(db: Session, user: User, pin: str) -> None:
    user.pin_hash = hash_secret(pin)
    user.pin_failed_attempts = 0
    user.pin_locked_until = None
    db.commit()


# --- access tokens ----------------------------------------------------------


def create_access_token(user: User) -> str:
    now = utcnow()
    claims = {
        "sub": str(user.id),
        "role": user.role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def user_id_from_access_token(token: str) -> int:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(401, "Your session expired. Sign in again.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid access token.") from exc
    if claims.get("type") != "access":
        raise HTTPException(401, "Invalid access token.")
    return int(claims["sub"])


# --- refresh tokens ---------------------------------------------------------


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_refresh_token(db: Session, user_id: int, family: str | None = None) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=_digest(token),
            family=family or secrets.token_hex(16),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        )
    )
    db.commit()
    return token


def rotate_refresh_token(db: Session, token: str) -> tuple[User, str]:
    """Spends a refresh token and returns its user and a new token from the same family.

    A token that was already spent means it was copied: the whole family is revoked,
    which signs out both the thief and the real user.
    """
    row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _digest(token)).with_for_update()
    )
    if row is None:
        db.rollback()
        raise HTTPException(401, "Sign in again.")
    if row.revoked_at is not None:
        revoke_family(db, row.family)
        raise HTTPException(401, "Sign in again.")
    if row.expires_at <= utcnow():
        db.rollback()
        raise HTTPException(401, "Your session expired. Sign in again.")
    row.revoked_at = utcnow()
    user = db.get(User, row.user_id)
    db.commit()
    return user, issue_refresh_token(db, row.user_id, row.family)


def revoke_refresh_token(db: Session, token: str) -> None:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _digest(token)))
    if row is not None:
        revoke_family(db, row.family)


def revoke_family(db: Session, family: str) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family == family, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()


def revoke_all(db: Session, user_id: int) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
