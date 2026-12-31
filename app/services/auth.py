"""Passwords, PINs, access tokens and refresh tokens."""

import hashlib
import secrets
import time
from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.infra.store import store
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
    refuse_suspended(user)  # only after the right password: it reveals the account exists
    user.login_failed_attempts = 0
    user.login_locked_until = None
    db.commit()
    return user


def refuse_suspended(user: User) -> None:
    if user.suspended_at is not None:
        raise HTTPException(403, "This account is suspended. Contact PayStream support.")


def check_pin(db: Session, user: User, pin: str) -> None:
    """Raises unless the PIN is right. Counts wrong PINs and locks after too many.

    Ends the caller's transaction: hashing is slow by design, so no lock is held during
    it. The counter is then read again under the row's lock, so parallel wrong guesses
    all count, and a right one that lands after the limit is still refused."""
    if user.pin_hash is None:
        raise HTTPException(409, "Set a transaction PIN in Settings before sending money.")
    checked = user.pin_hash
    db.commit()
    right = not _locked(user.pin_locked_until) and verify_secret(checked, pin)
    user = db.get(User, user.id, with_for_update=True, populate_existing=True)
    if minutes := _locked(user.pin_locked_until):
        raise HTTPException(429, f"Too many wrong PINs. Try again in {minutes} minutes.")
    if right and user.pin_hash == checked:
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


def create_access_token(user: User, sid: str | None = None) -> str:
    """A short-lived token. sid names the sign-in (refresh token family) it belongs to,
    so signing out can end it before it expires."""
    now = utcnow()
    claims = {
        "sub": str(user.id),
        "role": user.role,
        "type": "access",
        "jti": secrets.token_hex(8),
        "iat": now,
        # Issue time in milliseconds: iat has whole seconds, too coarse to tell a token
        # issued just before a password change from one issued just after it.
        "ims": time.time_ns() // 1_000_000,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    if sid:
        claims["sid"] = sid
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def access_claims(token: str) -> dict:
    """The token's claims if it is a valid, unexpired, not-revoked access token."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(401, "Your session expired. Sign in again.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid access token.") from exc
    if claims.get("type") != "access":
        raise HTTPException(401, "Invalid access token.")
    if claims.get("sid") and store.session_revoked(claims["sid"]):
        raise HTTPException(401, "You signed out. Sign in again.")
    before = store.tokens_revoked_before(int(claims["sub"]))
    if before is not None and claims.get("ims", claims["iat"] * 1000) < before:
        raise HTTPException(401, "Your session ended. Sign in again.")
    return claims


def user_id_from_access_token(token: str) -> int:
    return int(access_claims(token)["sub"])


def _end_access_tokens(user_id: int) -> None:
    """Access tokens issued before now stop working, before they expire."""
    store.revoke_tokens_before(
        user_id, time.time_ns() // 1_000_000, ttl=settings.access_token_minutes * 60 + 60
    )


# --- refresh tokens ---------------------------------------------------------


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_session(db: Session, user_id: int, family: str | None = None) -> tuple[str, str]:
    """A new refresh token. Returns (token, family); the family names the sign-in."""
    token = secrets.token_urlsafe(32)
    family = family or secrets.token_hex(16)
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=_digest(token),
            family=family,
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        )
    )
    db.commit()
    return token, family


def issue_refresh_token(db: Session, user_id: int, family: str | None = None) -> str:
    return issue_session(db, user_id, family)[0]


def rotate_refresh_token(db: Session, token: str) -> tuple[User, str, str]:
    """Spends a refresh token. Returns its user, a new token from the same family, and
    the family.

    A token spent again means it was copied: the whole family is revoked, which signs
    out both the thief and the real user. (Browser tabs share one cookie, so the web app
    refreshes one tab at a time: see refreshOnce in frontend/src/lib/api.ts.)
    """
    row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _digest(token)).with_for_update()
    )
    if row is None:
        db.rollback()
        raise HTTPException(401, "Sign in again.")
    if row.expires_at <= utcnow():
        db.rollback()
        raise HTTPException(401, "Your session expired. Sign in again.")
    if row.revoked_at is not None:
        revoke_family(db, row.family)
        raise HTTPException(401, "Sign in again.")
    user = db.get(User, row.user_id)
    if user.suspended_at is not None:
        db.rollback()
        refuse_suspended(user)
    row.revoked_at = row.rotated_at = utcnow()
    db.commit()
    return user, issue_refresh_token(db, row.user_id, row.family), row.family


def revoke_refresh_token(db: Session, token: str) -> tuple[str, int] | None:
    """Signs out the sign-in this token belongs to. Returns its family and user."""
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _digest(token)))
    if row is None:
        db.rollback()
        return None
    family, user_id = row.family, row.user_id
    revoke_family(db, family)
    return family, user_id


def revoke_family(db: Session, family: str) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family == family, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
    # Its access tokens stop working too, not just when they expire.
    store.revoke_session(family, ttl=settings.access_token_minutes * 60 + 60)


def revoke_all(db: Session, user_id: int) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
    _end_access_tokens(user_id)
