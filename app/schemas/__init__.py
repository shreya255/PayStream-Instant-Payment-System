from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransferRequest(BaseModel):
    from_account_id: int
    to_account_id: int
    amount_cents: int = Field(gt=0, lt=10**15)

    @model_validator(mode="after")
    def _distinct_accounts(self):
        if self.from_account_id == self.to_account_id:
            raise ValueError("from_account_id and to_account_id must differ")
        return self


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    idempotency_key: str
    from_account_id: int
    to_account_id: int
    amount_cents: int
    status: str
    attempts: int
    fraud_flagged: bool
    fraud_reasons: str | None
    created_at: datetime


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner: str
    balance_cents: int
