from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Account, Transaction
from app.schemas import AccountOut, TransactionOut, TransferRequest
from app.services import fraud, settlement, transfers

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]


@router.post("/transfers", response_model=TransactionOut, status_code=201)
def create_transfer(
    req: TransferRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=64)],
    db: Db,
    bank: Annotated[settlement.Bank, Depends(settlement.get_bank)],
):
    txn, replayed = transfers.submit(db, idempotency_key, req, bank)
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        background_tasks.add_task(fraud.check_transaction, txn.id)
    return txn


@router.get("/transfers/{txn_id}", response_model=TransactionOut)
def get_transfer(txn_id: int, db: Db):
    txn = db.get(Transaction, txn_id)
    if txn is None:
        raise HTTPException(404, "transfer not found")
    return txn


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: Db):
    return db.scalars(select(Account).order_by(Account.id)).all()


@router.get("/accounts/{account_id}/transfers", response_model=list[TransactionOut])
def account_transfers(account_id: int, db: Db):
    involved = or_(
        Transaction.from_account_id == account_id, Transaction.to_account_id == account_id
    )
    # shortcut: newest 50 only, add paging if the activity feed needs history
    query = select(Transaction).where(involved).order_by(Transaction.id.desc()).limit(50)
    return db.scalars(query).all()


@router.get("/accounts/{account_id}", response_model=AccountOut)
def get_account(account_id: int, db: Db):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "account not found")
    return account


@router.get("/fraud/flagged", response_model=list[TransactionOut])
def flagged_transfers(db: Db):
    query = select(Transaction).where(Transaction.fraud_flagged).order_by(Transaction.id)
    return db.scalars(query).all()
