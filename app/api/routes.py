"""The original 0.1 endpoints, kept at their old paths for existing clients.

They now need an access token: a caller can only move money out of their own wallet and
only read accounts and transfers they take part in. Account listings and the fraud queue
are for administrators.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import or_, select

from app.api.deps import Admin, CurrentUser, Db, Wallet, is_admin
from app.api.limits import enforce
from app.api.v1 import _check_pin
from app.config import settings
from app.models import Account, Transaction
from app.schemas import AccountOut, TransactionOut, TransferRequest
from app.services import devices, settlement, transfers

router = APIRouter(tags=["0.1 API"])


@router.post("/transfers", response_model=TransactionOut, status_code=201)
def create_transfer(
    req: TransferRequest,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=64)],
    db: Db,
    user: CurrentUser,
    wallet: Wallet,
    bank: Annotated[settlement.Bank, Depends(settlement.get_bank)],
    x_transaction_pin: Annotated[str | None, Header(max_length=6)] = None,
):
    """Needs your PIN in X-Transaction-Pin: an access token alone can't move money."""
    enforce("payment", user.id)
    if req.from_account_id != wallet.id:
        raise HTTPException(403, "You can only send money from your own wallet.")
    if settings.transfers_require_pin:
        if x_transaction_pin is None:
            raise HTTPException(403, "Send your PIN in the X-Transaction-Pin header.")
        _check_pin(db, user, x_transaction_pin, request, "transfer")
    txn, replayed = transfers.submit(
        db, idempotency_key, req, bank, device_id=devices.fingerprint(request)
    )
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return txn


@router.get("/transfers/{txn_id}", response_model=TransactionOut)
def get_transfer(txn_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    txn = db.get(Transaction, txn_id)
    if txn is None or not (is_admin(user) or wallet.id in (txn.from_account_id, txn.to_account_id)):
        raise HTTPException(404, "transfer not found")
    return txn


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: Db, _admin: Admin):
    return db.scalars(select(Account).order_by(Account.id)).all()


def _own_or_admin(account_id: int, user, wallet: Account) -> None:
    if account_id != wallet.id and not is_admin(user):
        raise HTTPException(404, "account not found")


@router.get("/accounts/{account_id}/transfers", response_model=list[TransactionOut])
def account_transfers(account_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    _own_or_admin(account_id, user, wallet)
    involved = or_(
        Transaction.from_account_id == account_id, Transaction.to_account_id == account_id
    )
    # newest 50 only; /api/v1/transactions has paging and filters
    query = select(Transaction).where(involved).order_by(Transaction.id.desc()).limit(50)
    return db.scalars(query).all()


@router.get("/accounts/{account_id}", response_model=AccountOut)
def get_account(account_id: int, db: Db, user: CurrentUser, wallet: Wallet):
    _own_or_admin(account_id, user, wallet)
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "account not found")
    return account


@router.get("/fraud/flagged", response_model=list[TransactionOut])
def flagged_transfers(db: Db, _admin: Admin):
    query = select(Transaction).where(Transaction.fraud_flagged).order_by(Transaction.id)
    return db.scalars(query).all()
