from datetime import timedelta

from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal
from app.models import Transaction


def check_transaction(txn_id: int) -> None:
    with SessionLocal() as db:
        txn = db.get(Transaction, txn_id)
        reasons = []
        if txn.amount_cents >= settings.fraud_amount_threshold_cents:
            reasons.append("amount_threshold")

        window_start = txn.created_at - timedelta(seconds=settings.fraud_velocity_window_seconds)
        recent = db.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.from_account_id == txn.from_account_id,
                Transaction.created_at >= window_start,
                Transaction.id <= txn.id,  # ids, not timestamps: later rows can share a timestamp
            )
        )
        if recent > settings.fraud_velocity_max:
            reasons.append("high_velocity")

        if reasons:
            txn.fraud_flagged = True
            txn.fraud_reasons = ",".join(reasons)
            db.commit()
