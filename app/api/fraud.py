"""Fraud monitoring for fraud analysts and administrators: what the fraud check scored,
what it held, the model behind it, and the approve or reject decisions on held payments.

Every figure is counted from the database or read from the model's saved metrics.
"""

import json
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import Analyst, Db
from app.api.limits import enforce
from app.config import settings
from app.models import (
    Account,
    FraudReview,
    RiskAssessment,
    Status,
    Transaction,
    TxnKind,
    User,
    utcnow,
)
from app.schemas import TxnView, as_utc
from app.services import audit, history, risk, settlement

router = APIRouter(prefix="/api/v1/fraud", tags=["Fraud monitoring"])
Bank = Annotated[settlement.Bank, Depends(settlement.get_bank)]


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=200)


def _view(db: Db, txn_id: int) -> TxnView:
    view = history.get_view(db, txn_id, 0, admin=True)
    if view is None:
        raise HTTPException(404, "Transaction not found.")
    return view


def _assessment_out(a: RiskAssessment, full: bool = False) -> dict:
    out = {
        "score": a.score,
        "band": a.band,
        "action": a.action,
        "mode": a.mode,
        "model_version": a.model_version,
        "probability": a.probability,
        "anomaly_percentile": a.anomaly_percentile,
        "rule_hits": a.rule_hits.split(",") if a.rule_hits else [],
        "reasons": json.loads(a.reasons),
        "created_at": as_utc(a.created_at),
    }
    if full:
        out["features"] = json.loads(a.features)
    return out


@router.get("/overview")
def overview(db: Db, _analyst: Analyst, days: Annotated[int, Query(ge=1, le=365)] = 30):
    """Totals, bands, actions, decisions, score distribution and a daily trend."""
    since = utcnow() - timedelta(days=days)
    rows = db.execute(
        select(
            RiskAssessment.score,
            RiskAssessment.band,
            RiskAssessment.action,
            RiskAssessment.mode,
            RiskAssessment.created_at,
        ).where(RiskAssessment.created_at >= since)
    ).all()
    bands = Counter(r.band for r in rows)
    histogram = [0] * 10
    daily: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        histogram[min(r.score // 10, 9)] += 1
        day = r.created_at.date().isoformat()
        daily[day][0] += 1
        daily[day][1] += r.band != "low"
    trend = []
    for i in range(min(days, 60) - 1, -1, -1):
        day = (utcnow() - timedelta(days=i)).date().isoformat()
        trend.append({"date": day, "monitored": daily[day][0], "flagged": daily[day][1]})
    held = Counter(
        db.scalars(
            select(Transaction.risk_action).where(Transaction.status == Status.ON_HOLD)
        ).all()
    )
    decisions = Counter(
        db.scalars(select(FraudReview.decision).where(FraudReview.created_at >= since)).all()
    )
    flagged = sum(v for k, v in bands.items() if k != "low")
    model = risk.current_model()
    return {
        "window_days": days,
        "monitored": len(rows),
        "flagged": flagged,
        "flagged_share": round(flagged / len(rows), 4) if rows else 0,
        "by_band": {b: bands.get(b, 0) for b in ("low", "medium", "high", "critical")},
        "by_action": dict(Counter(r.action for r in rows)),
        "by_mode": dict(Counter(r.mode for r in rows)),
        "held_now": {a: held.get(a, 0) for a in ("verify", "hold", "review")},
        "decisions": dict(decisions),
        "score_histogram": [
            {"from": i * 10, "to": i * 10 + 9 if i < 9 else 100, "count": c}
            for i, c in enumerate(histogram)
        ],
        "trend": trend,
        "model_version": model.version if model else None,
    }


@router.get("/alerts")
def alerts(
    db: Db,
    _analyst: Analyst,
    state: Literal["held", "flagged", "all"] = "held",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """Payments to look at: held ones first by deadline, or every flagged one, newest first."""
    query = select(Transaction, RiskAssessment).join(
        RiskAssessment, RiskAssessment.transaction_id == Transaction.id
    )
    if state == "held":
        query = query.where(Transaction.status == Status.ON_HOLD).order_by(Transaction.hold_until)
    elif state == "flagged":
        query = query.where(RiskAssessment.band != "low").order_by(Transaction.id.desc())
    else:
        query = query.order_by(Transaction.id.desc())
    out = []
    for txn, assessment in db.execute(query.limit(limit)).all():
        out.append(
            {
                "transaction": _view(db, txn.id),
                "assessment": _assessment_out(assessment),
                "hold_until": as_utc(txn.hold_until),
            }
        )
    return out


@router.get("/transactions/{txn_id}")
def investigate(txn_id: int, db: Db, _analyst: Analyst):
    """Everything about one scored payment: the assessment with its inputs, the
    investigation history, the status timeline and the payer's recent payments."""
    view = _view(db, txn_id)
    txn = db.get(Transaction, txn_id)
    assessment = db.scalar(select(RiskAssessment).where(RiskAssessment.transaction_id == txn_id))
    names = {u.id: u.full_name for u in db.scalars(select(User))}
    reviews = [
        {
            "decision": r.decision,
            "actor": r.actor,
            "actor_name": names.get(r.actor_user_id) if r.actor_user_id else None,
            "note": r.note,
            "at": as_utc(r.created_at),
        }
        for r in db.scalars(
            select(FraudReview).where(FraudReview.transaction_id == txn_id).order_by(FraudReview.id)
        )
    ]
    recent = db.scalars(
        select(Transaction.id)
        .where(
            Transaction.from_account_id == txn.from_account_id,
            Transaction.kind == TxnKind.TRANSFER,
            Transaction.id != txn_id,
        )
        .order_by(Transaction.id.desc())
        .limit(8)
    ).all()
    payer = db.get(Account, txn.from_account_id)
    return {
        "transaction": view,
        "assessment": _assessment_out(assessment, full=True) if assessment else None,
        "hold_until": as_utc(txn.hold_until),
        "reviews": reviews,
        "timeline": history.timeline(db, txn_id, None, admin=True),
        "payer_since": as_utc(payer.created_at) if payer else None,
        "payer_recent": [_view(db, i) for i in recent],
    }


@router.post("/transactions/{txn_id}/decision", response_model=TxnView)
def decide(txn_id: int, body: DecisionIn, request: Request, db: Db, analyst: Analyst, bank: Bank):
    """Approve sends a held payment to the bank; reject returns the money to the payer."""
    enforce("fraud_decision", analyst.id)
    approve = body.decision == "approve"
    txn = risk.decide(db, txn_id, analyst, approve, body.note.strip(), bank)
    audit.record(
        db,
        f"fraud.{body.decision}",
        actor_user_id=analyst.id,
        target_type="transaction",
        target_id=txn.id,
        request=request,
        details={"status": txn.status},
    )
    db.commit()
    return _view(db, txn.id)


@router.get("/reviews")
def reviews(db: Db, _analyst: Analyst, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    """The investigation history across all payments, newest first."""
    names = {u.id: u.full_name for u in db.scalars(select(User))}
    rows = db.execute(
        select(FraudReview, Transaction.reference, Transaction.amount_cents)
        .join(Transaction, Transaction.id == FraudReview.transaction_id)
        .order_by(FraudReview.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "transaction_id": r.transaction_id,
            "reference": ref,
            "amount_cents": cents,
            "decision": r.decision,
            "actor": r.actor,
            "actor_name": names.get(r.actor_user_id) if r.actor_user_id else None,
            "note": r.note,
            "at": as_utc(r.created_at),
        }
        for r, ref, cents in rows
    ]


@router.get("/model")
def model_card(db: Db, _analyst: Analyst):
    """The model in use: version, training data, settings, weights, thresholds and the
    metrics measured on its test split when it was trained."""
    model = risk.current_model()
    thresholds = {
        "low": [0, settings.fraud_band_medium - 1],
        "medium": [settings.fraud_band_medium, settings.fraud_band_high - 1],
        "high": [settings.fraud_band_high, settings.fraud_band_critical - 1],
        "critical": [settings.fraud_band_critical, 100],
    }
    actions = {b: getattr(settings, f"fraud_action_{b}") for b in thresholds}
    base = {
        "bands": thresholds,
        "actions": actions,
        "rule_points": settings.fraud_rule_points,
        "screening_enabled": settings.fraud_screening_enabled,
        "assessments_total": db.scalar(select(func.count()).select_from(RiskAssessment)),
    }
    if model is None:
        root = risk.model_dir()
        return {
            **base,
            "loaded": False,
            "mode": "rules_only",
            "reason": "model switched off"
            if not settings.fraud_model_enabled
            else f"no readable model in {root.as_posix()}",
        }
    meta = model.meta
    w_model, w_anomaly = risk.weights(model)
    return {
        **base,
        "loaded": True,
        "mode": "hybrid",
        "version": model.version,
        "created_at": meta.get("created_at"),
        "synthetic_data": meta.get("synthetic_data", True),
        "dataset": meta.get("dataset"),
        "splits": meta.get("splits"),
        "classifier": {
            "type": "XGBoost",
            "params": meta.get("classifier", {}).get("params"),
        },
        "calibration": meta.get("calibration"),
        "anomaly_model": meta.get("anomaly_model"),
        "weights": {"model": w_model, "anomaly": w_anomaly, "saved": meta.get("weights")},
        "features": meta.get("features"),
        "metrics": model.metrics(),
    }
