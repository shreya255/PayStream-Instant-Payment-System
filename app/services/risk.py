"""Fraud scoring before settlement, and what happens to payments it holds.

transfers.submit calls screen() after the payer's money is reserved and before the bank
sees the payment. screen() scores the payment from the database (app.ml.features with
the payer's and payee's history up to it), records the assessment, and either lets it
go on or moves it to ON_HOLD with the money still reserved:

    approve  low risk: settles straight away
    verify   the payer confirms it was them (PIN) within FRAUD_VERIFY_MINUTES,
             otherwise it is cancelled and the money returned
    hold     waits FRAUD_HOLD_MINUTES, then settles unless an analyst rejects it
    review   waits for an analyst; returned to the payer after FRAUD_REVIEW_HOURS

ON_HOLD -> PENDING (then settle) or ON_HOLD -> CANCELLED (then the hold is released), in
one database transaction each, like every other status change. The reconciler never
touches ON_HOLD payments; release_due() moves them on when their time is up.

The score is the model blend plus rule points (app.ml.model.combine). If the model is
missing or fails, the rules alone set it.
"""

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import start_read, with_retries
from app.events import schemas
from app.events.outbox import enqueue
from app.ml import model as fraud_model
from app.ml.features import Inbound, PaymentContext, PriorPayment, compute
from app.models import (
    Account,
    AccountKind,
    FraudReview,
    RiskAction,
    RiskAssessment,
    RiskBand,
    Status,
    Transaction,
    TxnKind,
    User,
    utcnow,
)
from app.services import ledger, lifecycle
from app.services.settlement import Bank, settle

log = logging.getLogger("paystream.fraud")

FAILED = (Status.FAILED, Status.REVERSED, Status.CANCELLED)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_REASON_MIN = 0.25  # SHAP value (log-odds) a feature needs to be named as a reason
CATEGORY_LABELS = {
    "person": "a person",
    "food_drink": "a food and drink seller",
    "groceries": "a grocery seller",
    "shopping": "a shop",
    "travel": "a travel seller",
    "electronics": "an electronics seller",
    "gift_cards": "a gift card seller",
    "gaming": "a gaming seller",
    "utilities": "a utility company",
}


@dataclass
class Reason:
    feature: str
    text: str
    impact: float  # SHAP value for model reasons, points for rules
    source: str  # model, rule or anomaly


@dataclass
class Assessment:
    score: int
    band: RiskBand
    action: RiskAction
    mode: str  # hybrid or rules_only
    model_version: str | None
    probability: float | None
    anomaly_percentile: float | None
    rule_hits: list[str]
    reasons: list[Reason]
    features: dict = field(default_factory=dict)


# --- configuration ------------------------------------------------------------------


def band_for(score: int) -> RiskBand:
    if score >= settings.fraud_band_critical:
        return RiskBand.CRITICAL
    if score >= settings.fraud_band_high:
        return RiskBand.HIGH
    if score >= settings.fraud_band_medium:
        return RiskBand.MEDIUM
    return RiskBand.LOW


def action_for(band: RiskBand) -> RiskAction:
    return RiskAction(getattr(settings, f"fraud_action_{band.value}"))


def hold_for(action: RiskAction) -> timedelta:
    if action == RiskAction.VERIFY:
        return timedelta(minutes=settings.fraud_verify_minutes)
    if action == RiskAction.HOLD:
        return timedelta(minutes=settings.fraud_hold_minutes)
    return timedelta(hours=settings.fraud_review_hours)


def model_dir() -> Path:
    root = Path(settings.fraud_model_dir)
    return root if root.is_absolute() else PROJECT_ROOT / root


def current_model() -> fraud_model.FraudModel | None:
    if not settings.fraud_model_enabled:
        return None
    return fraud_model.load(model_dir())


def weights(model: fraud_model.FraudModel) -> tuple[float, float]:
    saved = model.meta.get("weights", {})
    w_model = float(settings.fraud_weight_model or saved.get("model", 0.9))
    w_anomaly = float(settings.fraud_weight_anomaly or saved.get("anomaly", 0.1))
    return w_model, w_anomaly


# --- features from the database -------------------------------------------------------


def payee_category(account: Account) -> str:
    if account.kind == AccountKind.MERCHANT:
        return account.merchant_category or "shopping"
    return "person"


def _created(db: Session, account: Account) -> datetime | None:
    if account.created_at is not None:
        return account.created_at
    if account.user_id is not None:
        return db.scalar(select(User.created_at).where(User.id == account.user_id))
    return None


def context_for(db: Session, txn: Transaction) -> PaymentContext:
    """The payment as the model sees it, from what the database held before it."""
    payer = db.get(Account, txn.from_account_id)
    payee = db.get(Account, txn.to_account_id)
    at = txn.created_at
    earlier = (
        select(
            Transaction.created_at,
            Transaction.amount_cents,
            Transaction.to_account_id,
            Transaction.device_id,
            Transaction.status,
            Account.kind,
            Account.merchant_category,
        )
        .join(Account, Account.id == Transaction.to_account_id)
        .where(
            Transaction.from_account_id == payer.id,
            Transaction.kind == TxnKind.TRANSFER,
            Transaction.id < txn.id,
            Transaction.created_at >= at - timedelta(days=90),
        )
    )
    history = []
    for when, cents, to_id, device, status, kind, merchant_category in db.execute(earlier):
        category = (merchant_category or "shopping") if kind == AccountKind.MERCHANT else "person"
        history.append(PriorPayment(when, cents, to_id, category, device, status in FAILED))
    inbound = [
        Inbound(when, from_id)
        for when, from_id in db.execute(
            select(Transaction.created_at, Transaction.from_account_id).where(
                Transaction.to_account_id == payee.id,
                Transaction.kind == TxnKind.TRANSFER,
                Transaction.id < txn.id,
                Transaction.created_at >= at - timedelta(days=1),
                Transaction.status.not_in(FAILED),
            )
        )
    ]
    return PaymentContext(
        at=at,
        amount_cents=txn.amount_cents,
        # The payment's own hold is already taken: add it back.
        balance_before_cents=payer.balance_cents + txn.amount_cents,
        payee_id=payee.id,
        payee_category=payee_category(payee),
        device_id=txn.device_id,
        payer_created_at=_created(db, payer),
        payee_created_at=_created(db, payee),
        payer_history=history,
        payee_inbound=inbound,
    )


def rule_hits(db: Session, txn: Transaction) -> list[str]:
    hits = []
    if txn.amount_cents >= settings.fraud_amount_threshold_cents:
        hits.append("amount_threshold")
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
        hits.append("high_velocity")
    return hits


# --- explanations -----------------------------------------------------------------------


def _money(cents: float) -> str:
    return f"${cents / 100:,.2f}"


def describe(name: str, features: dict, amount_cents: int) -> str:
    """Plain words for one feature's value."""
    value = features.get(name)
    if value is None and name in features:
        return {
            "account_age_days": "The payer's account age is unknown",
            "payee_account_age_days": "The payee's account age is unknown",
            "new_device": "The device could not be identified",
            "seconds_since_last_log": "No earlier payments to compare with",
            "avg_amount_90d_log": "No earlier payments to compare with",
            "amount_to_avg_ratio": "No earlier payments to compare with",
            "amount_zscore_90d": "Too few earlier payments to know the usual amount",
            "category_share_90d": "No spending history in the last 90 days",
        }.get(name, f"{name.replace('_', ' ')} unknown")
    hour = int(features.get("hour_of_day") or 0)
    match name:
        case "amount_log":
            return f"Amount of {_money(amount_cents)}"
        case "amount_to_avg_ratio":
            return f"{value:.1f}x the payer's average payment"
        case "amount_zscore_90d":
            if value > 2:
                return "Much larger than the payer's usual payments"
            return "In line with the payer's usual payments"
        case "avg_amount_90d_log":
            return f"The payer usually pays about {_money(100 * (10**value - 1))}"
        case "amount_to_balance":
            return f"Uses {min(value, 1):.0%} of the available balance"
        case "new_device":
            return "First payment from this device" if value else "From a device used before"
        case "new_payee":
            return "First payment to this payee" if value else "Paid this payee before"
        case "hour_of_day" | "is_night":
            if hour < 6:
                return f"Sent at {hour:02d}:00 UTC, in the night"
            return f"Sent at {hour:02d}:00 UTC"
        case "account_age_days":
            return f"The payer's account is {value:.0f} days old"
        case "payee_account_age_days":
            return f"The payee's account is {value:.0f} days old"
        case "txn_count_1h":
            return f"{value:.0f} payment attempts in the hour before"
        case "txn_count_24h":
            return f"{value:.0f} payment attempts in the day before"
        case "txn_count_30d":
            return f"{value:.0f} payment attempts in the last 30 days"
        case "seconds_since_last_log":
            seconds = 10**value - 1
            if seconds < 1:
                return "Less than a second after the previous payment"
            if seconds < 120:
                return f"Only {seconds:.0f} seconds after the previous payment"
            if seconds < 7_200:
                return f"{seconds / 60:.0f} minutes after the previous payment"
            return f"{seconds / 86_400:.1f} days since the previous payment"
        case "failed_24h":
            return f"{value:.0f} failed payments in the day before"
        case "distinct_payees_24h":
            return f"Paid {value:.0f} different payees in the day before"
        case "payee_distinct_senders_24h":
            return f"The payee was paid by {value:.0f} different people in the last day"
        case "category_share_90d":
            return f"{value:.0%} of the payer's recent spending went to this kind of payee"
        case "payee_category":
            return f"The payee is {CATEGORY_LABELS.get(str(value), 'a merchant')}"
    return name.replace("_", " ")


RULE_TEXT = {
    "amount_threshold": "Amount is at or above the review limit",
    "high_velocity": "Many payments in a short time",
}


def _reasons(assessment: Assessment, contributions: dict[str, float] | None, amount: int):
    reasons = [
        Reason(hit, RULE_TEXT.get(hit, hit), float(settings.fraud_rule_points), "rule")
        for hit in assessment.rule_hits
    ]
    if contributions:
        top = sorted(contributions.items(), key=lambda item: -item[1])
        for name, impact in top[:4]:
            if impact >= MODEL_REASON_MIN:
                text = describe(name, assessment.features, amount)
                reasons.append(Reason(name, text, round(impact, 3), "model"))
    pct = assessment.anomaly_percentile
    if pct is not None and pct >= 0.99:
        reasons.append(
            Reason("anomaly", "Very unlike normal payments (top 1% by anomaly)", pct, "anomaly")
        )
    return reasons


# --- scoring ------------------------------------------------------------------------------


def assess(db: Session, txn: Transaction) -> Assessment:
    """Scores one payment. Reads only."""
    features = compute(context_for(db, txn))
    hits = rule_hits(db, txn)
    points = settings.fraud_rule_points * len(hits)
    model = current_model()
    prediction = None
    if model is not None:
        try:
            prediction = model.predict([features])[0]
        except Exception:
            log.exception("fraud model failed on transaction %s: rules only", txn.id)
    if prediction is not None:
        w_model, w_anomaly = weights(model)
        score = fraud_model.combine(
            prediction.probability, prediction.anomaly_percentile, points, w_model, w_anomaly
        )
    else:
        score = fraud_model.combine(None, None, points, 0, 0)
    band = band_for(score)
    out = Assessment(
        score=score,
        band=band,
        action=action_for(band),
        mode="hybrid" if prediction else "rules_only",
        model_version=model.version if prediction else None,
        probability=round(prediction.probability, 5) if prediction else None,
        anomaly_percentile=round(prediction.anomaly_percentile, 4) if prediction else None,
        rule_hits=hits,
        reasons=[],
        features={k: (round(v, 5) if isinstance(v, float) else v) for k, v in features.items()},
    )
    out.reasons = _reasons(out, prediction.contributions if prediction else None, txn.amount_cents)
    return out


def _lock(db: Session, txn_id: int) -> Transaction | None:
    return db.get(Transaction, txn_id, with_for_update=True, populate_existing=True)


def _review(
    db: Session, txn: Transaction, decision: str, actor: str, user_id: int | None, note: str
):
    db.add(
        FraudReview(
            transaction_id=txn.id,
            decision=decision,
            actor=actor[:40],
            actor_user_id=user_id,
            note=note[:300] if note else None,
        )
    )


HOLD_REASON = {
    RiskAction.VERIFY: "waiting for the payer to confirm it was them",
    RiskAction.HOLD: "held for a security check",
    RiskAction.REVIEW: "waiting for a fraud analyst",
}


def screen(db: Session, txn: Transaction) -> Transaction:
    """Scores a PENDING payment and holds it if the score says so. Returns it, locked
    and committed. Payments that never leave PayStream (demo funds) are not scored."""
    if txn.kind != TxnKind.TRANSFER or not settings.fraud_screening_enabled:
        return txn
    start_read(db)  # scoring reads a lot and changes nothing: don't hold up other payments
    assessment = assess(db, txn)
    db.commit()  # end the read before taking row locks

    def run() -> Transaction:
        locked = _lock(db, txn.id)
        if locked.status != Status.PENDING or locked.risk_score is not None:
            db.commit()  # already screened, or moved on elsewhere
            return locked
        record(db, locked, assessment)
        if assessment.action != RiskAction.APPROVE:
            locked.hold_until = utcnow() + hold_for(assessment.action)
            why = HOLD_REASON[assessment.action]
            lifecycle.transition(db, locked, Status.ON_HOLD, reason=why, actor="risk")
            _review(
                db,
                locked,
                "HELD",
                "risk",
                None,
                f"score {assessment.score} ({assessment.band}): {why}",
            )
        db.commit()
        return locked

    return with_retries(db, run)


def record(db: Session, txn: Transaction, assessment: Assessment) -> RiskAssessment:
    """Stores an assessment on a locked transaction and raises the alert if it is risky."""
    row = RiskAssessment(
        transaction_id=txn.id,
        score=assessment.score,
        band=assessment.band,
        action=assessment.action,
        mode=assessment.mode,
        model_version=assessment.model_version,
        probability=assessment.probability,
        anomaly_percentile=assessment.anomaly_percentile,
        rule_hits=",".join(assessment.rule_hits) or None,
        reasons=json.dumps([asdict(r) for r in assessment.reasons]),
        features=json.dumps(assessment.features),
    )
    db.add(row)
    txn.risk_score = assessment.score
    txn.risk_band = assessment.band
    txn.risk_action = assessment.action
    if assessment.band != RiskBand.LOW and not txn.fraud_flagged:
        codes = [r.feature for r in assessment.reasons] or [f"score_{assessment.score}"]
        txn.fraud_flagged = True
        txn.fraud_reasons = ",".join(codes)[:200]
        enqueue(
            db,
            schemas.FRAUD_DETECTED,
            txn.id,
            schemas.FraudData(
                transaction_id=txn.id,
                reference=txn.reference or f"PS-{txn.id:08d}",
                from_account_id=txn.from_account_id,
                to_account_id=txn.to_account_id,
                amount_cents=txn.amount_cents,
                reasons=codes,
                risk_score=assessment.score,
                band=assessment.band,
                action=assessment.action,
            ),
        )
    return row


# --- decisions ------------------------------------------------------------------------------


def _held(db: Session, txn_id: int) -> Transaction:
    txn = _lock(db, txn_id)
    if txn is None:
        db.rollback()
        raise HTTPException(404, "Payment not found.")
    if txn.status != Status.ON_HOLD:
        db.rollback()
        raise HTTPException(409, f"This payment is {txn.status.lower().replace('_', ' ')}.")
    return txn


def _release_to_bank(
    db: Session, txn_id: int, decision: str, actor: str, user_id: int | None, note: str, bank
) -> Transaction:
    def run() -> Transaction:
        txn = _held(db, txn_id)
        txn.hold_until = None
        _review(db, txn, decision, actor, user_id, note)
        lifecycle.transition(db, txn, Status.PENDING, reason=note, actor=actor)
        db.commit()
        return txn

    txn = with_retries(db, run)
    return settle(db, txn, bank)


def _return_to_payer(
    db: Session, txn_id: int, decision: str, actor: str, user_id: int | None, note: str
) -> Transaction:
    def run() -> Transaction:
        txn = _held(db, txn_id)
        txn.hold_until = None
        _review(db, txn, decision, actor, user_id, note)
        lifecycle.transition(db, txn, Status.CANCELLED, reason=note, actor=actor)
        ledger.release(db, txn)
        db.commit()
        return txn

    return with_retries(db, run)


def confirm_by_payer(db: Session, txn_id: int, user: User, bank: Bank) -> Transaction:
    """The payer says it was them. Only for payments waiting on that (verify)."""
    txn = db.get(Transaction, txn_id)
    if txn is None or txn.risk_action != RiskAction.VERIFY:
        raise HTTPException(409, "This payment doesn't need your confirmation.")
    if txn.hold_until is not None and txn.hold_until <= utcnow():
        raise HTTPException(409, "The time to confirm has passed; the payment will be returned.")
    return _release_to_bank(
        db,
        txn_id,
        "CONFIRMED_BY_PAYER",
        f"user:{user.id}",
        user.id,
        "payer confirmed it was them",
        bank,
    )


def cancel_by_payer(db: Session, txn_id: int, user: User) -> Transaction:
    return _return_to_payer(
        db,
        txn_id,
        "CANCELLED_BY_PAYER",
        f"user:{user.id}",
        user.id,
        "cancelled by the payer during the security check; hold released",
    )


def decide(
    db: Session, txn_id: int, analyst: User, approve: bool, note: str, bank: Bank
) -> Transaction:
    actor = f"analyst:{analyst.id}"
    if approve:
        why = f"approved after fraud review: {note}" if note else "approved after fraud review"
        return _release_to_bank(db, txn_id, "APPROVED", actor, analyst.id, why, bank)
    why = f"rejected after fraud review: {note}" if note else "rejected after fraud review"
    return _return_to_payer(db, txn_id, "REJECTED", actor, analyst.id, why + "; hold released")


def due_holds(db: Session, now: datetime | None = None, limit: int = 100) -> list[int]:
    now = now or utcnow()
    return list(
        db.scalars(
            select(Transaction.id)
            .where(Transaction.status == Status.ON_HOLD, Transaction.hold_until <= now)
            .order_by(Transaction.hold_until)
            .limit(limit)
        )
    )


def release_due(db: Session, bank: Bank, now: datetime | None = None) -> dict[str, int]:
    """Moves on held payments whose time is up. Safe to run on several workers."""
    now = now or utcnow()
    counts = {"sent": 0, "returned": 0, "skipped": 0}
    ids = due_holds(db, now)
    db.commit()
    for txn_id in ids:
        txn = db.get(Transaction, txn_id, populate_existing=True)
        db.commit()
        if txn is None or txn.status != Status.ON_HOLD or txn.hold_until > now:
            counts["skipped"] += 1
            continue
        payer_id = db.get(Account, txn.from_account_id).user_id
        payer = db.get(User, payer_id, populate_existing=True) if payer_id else None
        suspended = payer is not None and payer.suspended_at is not None
        db.commit()
        try:
            if suspended:
                why = "the payer's account is suspended; hold released"
                _return_to_payer(db, txn_id, "EXPIRED", "system", None, why)
                counts["returned"] += 1
            elif txn.risk_action == RiskAction.HOLD:
                _release_to_bank(
                    db,
                    txn_id,
                    "HOLD_ELAPSED",
                    "system",
                    None,
                    "security hold ended without an objection",
                    bank,
                )
                counts["sent"] += 1
            else:
                why = (
                    "not confirmed by the payer in time; hold released"
                    if txn.risk_action == RiskAction.VERIFY
                    else "no fraud decision in time; hold released"
                )
                _return_to_payer(db, txn_id, "EXPIRED", "system", None, why)
                counts["returned"] += 1
        except HTTPException:  # decided elsewhere meanwhile
            counts["skipped"] += 1
    return counts
