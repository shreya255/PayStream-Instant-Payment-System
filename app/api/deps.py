from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Account, Role, User
from app.services import audit
from app.services.auth import user_id_from_access_token
from app.services.users import wallet_of

Db = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False, description="Access token from /api/v1/auth/login")


def current_user(
    db: Db, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    if creds is None:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, user_id_from_access_token(creds.credentials))
    if user is None:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def current_wallet(db: Db, user: CurrentUser) -> Account:
    return wallet_of(db, user)


Wallet = Annotated[Account, Depends(current_wallet)]


def admin_user(request: Request, db: Db, user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        db.rollback()
        audit.record(
            db,
            "admin.access_denied",
            "denied",
            actor_user_id=user.id,
            request=request,
            details={"path": request.url.path, "method": request.method},
        )
        db.commit()
        raise HTTPException(403, "Only administrators can do this.")
    return user


Admin = Annotated[User, Depends(admin_user)]


def is_admin(user: User) -> bool:
    return user.role == Role.ADMIN


def analyst_user(request: Request, db: Db, user: CurrentUser) -> User:
    """Fraud analysts and administrators: they review payments the fraud check held."""
    if user.role not in (Role.ADMIN, Role.FRAUD_ANALYST):
        db.rollback()
        audit.record(
            db,
            "fraud.access_denied",
            "denied",
            actor_user_id=user.id,
            request=request,
            details={"path": request.url.path, "method": request.method},
        )
        db.commit()
        raise HTTPException(403, "Only fraud analysts and administrators can do this.")
    return user


Analyst = Annotated[User, Depends(analyst_user)]
