"""Fraud features: one definition, used to build the training data and to score live payments.

Every feature describes a payment using only what was known before it was made: the
payer's earlier payments, the payee's earlier incoming payments, the balance, the device
and the account ages. compute() drops any history dated at or after the payment itself,
so a caller cannot leak the future into a feature by passing too much.

Money arrives as integer cents. Features are floats because they feed a model; they never
flow back into balances.
"""

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

# What a payee is. People are "person"; merchants carry their own category.
PAYEE_CATEGORIES = (
    "person",
    "food_drink",
    "groceries",
    "shopping",
    "travel",
    "electronics",
    "gift_cards",
    "gaming",
    "utilities",
)

NUMERIC_FEATURES = [
    "amount_log",  # log10(1 + amount in dollars)
    "hour_of_day",  # 0-23, platform time (UTC)
    "is_night",  # 1 between 00:00 and 05:59
    "account_age_days",  # payer's account; missing when unknown
    "payee_account_age_days",  # missing when unknown
    "new_payee",  # 1 if the payer has never successfully paid this payee
    "new_device",  # 1 if this device never made a successful payment; missing if unknown
    "txn_count_1h",  # payment attempts in the hour before
    "txn_count_24h",
    "txn_count_30d",  # transaction frequency
    "seconds_since_last_log",  # log10(1 + seconds) since the last attempt; missing if none
    "avg_amount_90d_log",  # historical average amount; missing without history
    "amount_to_avg_ratio",  # this amount over that average; missing without history
    "amount_zscore_90d",  # spending pattern; missing with fewer than 3 earlier payments
    "amount_to_balance",  # share of the available balance this payment uses
    "failed_24h",  # failed attempts in the day before
    "distinct_payees_24h",  # different payees paid in the day before
    "payee_distinct_senders_24h",  # different people who paid this payee in the day before
    "category_share_90d",  # share of 90-day spend in this payee's category; missing if none
]
CATEGORICAL_FEATURES = ["payee_category"]
ALL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


@dataclass(frozen=True)
class PriorPayment:
    """One of the payer's earlier payment attempts."""

    at: datetime
    amount_cents: int
    payee_id: int
    payee_category: str
    device_id: str | None
    failed: bool


@dataclass(frozen=True)
class Inbound:
    """An earlier payment into the payee."""

    at: datetime
    payer_id: int


@dataclass
class PaymentContext:
    at: datetime
    amount_cents: int
    balance_before_cents: int  # available to spend before this payment
    payee_id: int
    payee_category: str
    device_id: str | None
    payer_created_at: datetime | None
    payee_created_at: datetime | None
    payer_history: Sequence[PriorPayment]
    payee_inbound: Sequence[Inbound]


def _age_days(created: datetime | None, at: datetime) -> float | None:
    if created is None:
        return None
    return max(0.0, (at - created).total_seconds() / 86_400)


def compute(ctx: PaymentContext) -> dict[str, float | str | None]:
    at = ctx.at
    history = [p for p in ctx.payer_history if p.at < at]  # nothing from the future
    inbound = [i for i in ctx.payee_inbound if i.at < at]
    succeeded = [p for p in history if not p.failed]
    last_90d = [p for p in succeeded if p.at >= at - timedelta(days=90)]
    amounts_90d = [p.amount_cents for p in last_90d]
    day_ago, hour_ago = at - timedelta(days=1), at - timedelta(hours=1)

    category = ctx.payee_category if ctx.payee_category in PAYEE_CATEGORIES else "person"
    dollars = ctx.amount_cents / 100
    average = statistics.fmean(amounts_90d) if amounts_90d else None
    if len(amounts_90d) >= 3:
        spread = max(statistics.pstdev(amounts_90d), 100.0)  # at least $1
        zscore = max(-10.0, min(50.0, (ctx.amount_cents - average) / spread))
    else:
        zscore = None
    last_at = max((p.at for p in history), default=None)
    known_devices = {p.device_id for p in succeeded if p.device_id}
    total_90d = sum(amounts_90d)
    category_90d = sum(p.amount_cents for p in last_90d if p.payee_category == category)

    return {
        "amount_log": math.log10(1 + dollars),
        "hour_of_day": float(at.hour),
        "is_night": 1.0 if at.hour < 6 else 0.0,
        "account_age_days": _age_days(ctx.payer_created_at, at),
        "payee_account_age_days": _age_days(ctx.payee_created_at, at),
        "new_payee": 0.0 if any(p.payee_id == ctx.payee_id for p in succeeded) else 1.0,
        "new_device": (
            None if ctx.device_id is None else (0.0 if ctx.device_id in known_devices else 1.0)
        ),
        "txn_count_1h": float(sum(p.at >= hour_ago for p in history)),
        "txn_count_24h": float(sum(p.at >= day_ago for p in history)),
        "txn_count_30d": float(sum(p.at >= at - timedelta(days=30) for p in history)),
        "seconds_since_last_log": (
            None if last_at is None else math.log10(1 + (at - last_at).total_seconds())
        ),
        "avg_amount_90d_log": None if average is None else math.log10(1 + average / 100),
        "amount_to_avg_ratio": None if not average else min(1000.0, ctx.amount_cents / average),
        "amount_zscore_90d": zscore,
        "amount_to_balance": min(5.0, ctx.amount_cents / max(ctx.balance_before_cents, 1)),
        "failed_24h": float(sum(p.failed and p.at >= day_ago for p in history)),
        "distinct_payees_24h": float(len({p.payee_id for p in history if p.at >= day_ago})),
        "payee_distinct_senders_24h": float(len({i.payer_id for i in inbound if i.at >= day_ago})),
        "category_share_90d": None if total_90d == 0 else category_90d / total_90d,
        "payee_category": category,
    }
