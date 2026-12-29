"""SYNTHETIC training data for the fraud model. No real people, accounts or money.

A seeded simulation of PayStream users over 180 days. Everyday payments, with the
legitimate oddities real wallets have, so that unusual is not the same as fraud: big
purchases, large first payments to new payees, late nights, new phones, rent, group
collections, friends paying someone who just joined, and quick runs of game top-ups.

Three labelled fraud patterns, which overlap with those on purpose:

* account_takeover  most of the balance goes to new payees, usually from a new device
                    and often at night, sometimes after a failed attempt or two;
* rapid_fire        a run of small payments to gift card and gaming sellers;
* mule_scam         victims are talked into paying an account, usually a new one, that
                    collects from many people in a few days.

Rows are produced in time order and every feature comes from app.ml.features.compute,
the same code that scores live payments, with only the history before each payment.

    python -m app.ml.dataset        writes ml/data/synthetic_payments.csv.gz
"""

import bisect
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.features import Inbound, PaymentContext, PriorPayment, compute

SIM_START = datetime(2026, 1, 1)
SIM_DAYS = 180
DATA_PATH = Path("ml/data/synthetic_payments.csv.gz")
DEFAULT_SEED = 20261229

MERCHANT_MIX = {
    "food_drink": 0.25,
    "groceries": 0.15,
    "shopping": 0.20,
    "travel": 0.06,
    "electronics": 0.07,
    "gift_cards": 0.05,
    "gaming": 0.06,
    "utilities": 0.16,
}
# Typical size of a payment to each kind of payee, relative to the payer's usual amount.
AMOUNT_FACTOR = {
    "person": 1.5,
    "food_drink": 0.5,
    "groceries": 1.6,
    "shopping": 2.0,
    "travel": 6.0,
    "electronics": 5.0,
    "gift_cards": 1.0,
    "gaming": 0.6,
    "utilities": 3.0,
}


@dataclass
class _Party:
    id: int
    category: str  # "person" or a merchant category
    created_at: datetime
    known_created_at: datetime | None  # what the platform has on record


@dataclass
class _User:
    party: _Party
    rate: float  # payments per day
    usual_cents: float
    hour_mu: float
    favorites: list[int]
    weights: np.ndarray
    devices: list[str]
    second_device_share: float
    new_phone_at: datetime | None


@dataclass(order=True)
class _Event:
    at: datetime
    seq: int
    kind: str = field(compare=False)  # pay or salary
    payer: int = field(compare=False)
    payee: int = field(compare=False, default=0)
    amount: int = field(compare=False, default=0)
    fraction: float | None = field(compare=False, default=None)  # of the balance, if set
    device: str | None = field(compare=False, default=None)
    label: int = field(compare=False, default=0)
    pattern: str = field(compare=False, default="normal")


class _Simulation:
    def __init__(self, seed: int, n_users: int, n_merchants: int, n_mules: int):
        self.rng = np.random.default_rng(seed)
        self.end = SIM_START + timedelta(days=SIM_DAYS)
        self.events: list[_Event] = []
        self.parties: dict[int, _Party] = {}
        self.users: dict[int, _User] = {}
        self.balances: dict[int, int] = defaultdict(int)
        self._seq = 0
        self._make_parties(n_users, n_merchants, n_mules)

    # --- set-up --------------------------------------------------------------------

    def _make_parties(self, n_users: int, n_merchants: int, n_mules: int) -> None:
        rng = self.rng
        for uid in range(1, n_users + 1):
            if rng.random() < 0.2:  # joined during the simulation
                created = SIM_START + timedelta(days=float(rng.uniform(0, SIM_DAYS - 10)))
            else:
                created = SIM_START - timedelta(days=float(rng.uniform(20, 1500)))
            known = None if rng.random() < 0.01 else created
            self.parties[uid] = _Party(uid, "person", created, known)
            self.balances[uid] = int(rng.lognormal(math.log(150_000), 0.9))

        categories = list(MERCHANT_MIX)
        probs = np.array(list(MERCHANT_MIX.values()))
        self.merchants: dict[str, list[int]] = defaultdict(list)
        for i in range(n_merchants):
            mid = n_users + 1 + i
            category = str(rng.choice(categories, p=probs / probs.sum()))
            created = SIM_START - timedelta(days=float(rng.uniform(60, 3000)))
            self.parties[mid] = _Party(mid, category, created, created)
            self.merchants[category].append(mid)
        for category in categories:  # every category has at least one seller
            if not self.merchants[category]:
                mid = max(self.parties) + 1
                self.parties[mid] = _Party(mid, category, SIM_START, SIM_START)
                self.merchants[category].append(mid)

        self.person_ids = list(range(1, n_users + 1))
        self.mules: list[tuple[int, datetime]] = []
        for _ in range(n_mules):
            mid = max(self.parties) + 1
            active = SIM_START + timedelta(days=float(rng.uniform(20, SIM_DAYS - 5)))
            # Most are opened days before use; some are older, bought or borrowed accounts.
            age = rng.uniform(0.5, 15) if rng.random() < 0.7 else rng.uniform(30, 200)
            created = active - timedelta(days=float(age))
            self.parties[mid] = _Party(mid, "person", created, created)
            self.mules.append((mid, active))

        for uid in self.person_ids:
            self.users[uid] = self._profile(uid)

    def _profile(self, uid: int) -> _User:
        rng = self.rng
        k = int(rng.integers(3, 9))
        favorites = []
        for _ in range(k):
            if rng.random() < 0.45:
                favorites.append(int(rng.choice(self.person_ids)))
            else:
                favorites.append(self._random_merchant())
        favorites = [f for f in favorites if f != uid] or [self._random_merchant()]
        start = max(self.parties[uid].created_at, SIM_START)
        new_phone = None
        if rng.random() < 0.15:
            new_phone = start + (self.end - start) * float(rng.uniform(0.2, 0.9))
        return _User(
            party=self.parties[uid],
            rate=float(rng.lognormal(math.log(0.17), 0.6)),
            usual_cents=float(rng.lognormal(math.log(2_500), 0.8)),
            hour_mu=float(np.clip(rng.normal(14, 3), 8, 21)),
            favorites=favorites,
            weights=rng.dirichlet(np.ones(len(favorites))),
            devices=[f"u{uid}-a", f"u{uid}-b"],
            second_device_share=0.3 if rng.random() < 0.25 else 0.0,
            new_phone_at=new_phone,
        )

    def _random_merchant(self, among: tuple[str, ...] | None = None) -> int:
        rng = self.rng
        if among is None:
            cats, probs = list(MERCHANT_MIX), np.array(list(MERCHANT_MIX.values()))
            category = str(rng.choice(cats, p=probs / probs.sum()))
        else:
            category = str(rng.choice(among))
        return int(rng.choice(self.merchants[category]))

    def _add(self, **kwargs) -> None:
        self._seq += 1
        self.events.append(_Event(seq=self._seq, **kwargs))

    def _at_hour(self, day: datetime, hour: float) -> datetime:
        hour = hour % 24
        base = day.replace(hour=0, minute=0, second=0, microsecond=0)
        return base + timedelta(hours=hour)

    # --- everyday life ---------------------------------------------------------------

    def everyday(self) -> None:
        rng = self.rng
        for uid, user in self.users.items():
            start = max(user.party.created_at, SIM_START)
            days = (self.end - start).total_seconds() / 86_400
            if days <= 0:
                continue
            # Income: a salary every two weeks or every month.
            period = 14 if rng.random() < 0.4 else 30
            at = start + timedelta(days=float(rng.uniform(0, period)))
            pay = int(rng.lognormal(math.log(180_000), 0.5))
            while at < self.end:
                self._add(at=at, kind="salary", payer=uid, amount=pay)
                at += timedelta(days=period)
            # Rent to a landlord, monthly, for some.
            if rng.random() < 0.3:
                landlord = int(rng.choice(self.person_ids))
                rent = int(user.usual_cents * float(rng.uniform(15, 40)))
                at = start + timedelta(days=float(rng.uniform(0, 5)))
                while at < self.end and landlord != uid:
                    self._add(
                        at=self._at_hour(at, rng.normal(user.hour_mu, 2)),
                        kind="pay",
                        payer=uid,
                        payee=landlord,
                        amount=rent,
                        device=self._device(user, at),
                    )
                    at += timedelta(days=30)
            # Everyday payments.
            n = int(rng.poisson(user.rate * days))
            for offset in np.sort(rng.uniform(0, days, n)):
                day = start + timedelta(days=float(offset))
                hour = rng.uniform(0, 6) if rng.random() < 0.04 else rng.normal(user.hour_mu, 2.5)
                at = self._at_hour(day, hour)
                if at < start or at >= self.end:
                    continue
                self._everyday_payment(uid, user, at)
        self._group_collections()
        self._welcomes()
        self._game_top_ups()

    def _everyday_payment(self, uid: int, user: _User, at: datetime) -> None:
        rng = self.rng
        if rng.random() < 0.85:
            payee = int(rng.choice(user.favorites, p=user.weights))
        elif rng.random() < 0.6:
            payee = self._random_merchant()
        else:
            payee = int(rng.choice(self.person_ids))
        if payee == uid:
            return
        category = self.parties[payee].category
        cents = user.usual_cents * AMOUNT_FACTOR[category] * float(rng.lognormal(0, 0.6))
        pattern = "normal"
        roll = rng.random()
        if roll < 0.02:  # a planned big purchase
            payee = self._random_merchant(("travel", "electronics"))
            cents = user.usual_cents * float(rng.uniform(25, 120))
        elif roll < 0.025:  # a deposit or a second-hand car: a lot, to someone new
            payee = int(rng.choice(self.person_ids))
            cents = user.usual_cents * float(rng.uniform(40, 120))
            pattern = "big_new_payee"
        if payee == uid:
            return
        self._add(
            at=at,
            kind="pay",
            payer=uid,
            payee=payee,
            amount=max(50, int(cents)),
            device=self._device(user, at),
            pattern=pattern,
        )

    def _device(self, user: _User, at: datetime) -> str | None:
        rng = self.rng
        roll = rng.random()
        if roll < 0.03:
            return None  # an older app version that sends no device
        if roll < 0.05:  # a borrowed phone or a fresh browser
            return f"u{user.party.id}-x{int(rng.integers(0, 10_000))}"
        primary = user.devices[0]
        if user.new_phone_at is not None and at >= user.new_phone_at:
            primary = f"u{user.party.id}-c"
        if rng.random() < user.second_device_share:
            return user.devices[1]
        return primary

    def _group_collections(self) -> None:
        """Legitimate: one person collects small amounts from many friends in a day."""
        rng = self.rng
        for _ in range(25):
            collector = int(rng.choice(self.person_ids))
            day = SIM_START + timedelta(days=float(rng.uniform(5, SIM_DAYS - 2)))
            share = int(rng.uniform(1_000, 5_000))
            for payer in rng.choice(self.person_ids, size=int(rng.integers(5, 13)), replace=False):
                payer = int(payer)
                user = self.users[payer]
                if payer == collector or user.party.created_at > day:
                    continue
                self._add(
                    at=self._at_hour(day, rng.normal(19, 2)),
                    kind="pay",
                    payer=payer,
                    payee=collector,
                    amount=share,
                    device=self._device(user, day),
                    pattern="group_collection",
                )

    def _welcomes(self) -> None:
        """Legitimate: friends pay someone in the first days after they join."""
        rng = self.rng
        for uid in self.person_ids:
            joined = self.parties[uid].created_at
            if joined < SIM_START or rng.random() > 0.6:
                continue
            for payer in self._established_users(int(rng.integers(1, 5))):
                if payer == uid:
                    continue
                user = self.users[payer]
                day = joined + timedelta(days=float(rng.uniform(0, 5)))
                if day >= self.end:
                    continue
                at = self._at_hour(day, rng.normal(user.hour_mu, 2.5))
                self._add(
                    at=at,
                    kind="pay",
                    payer=payer,
                    payee=uid,
                    amount=int(user.usual_cents * float(rng.lognormal(0.4, 0.7))),
                    device=self._device(user, at),
                    pattern="new_friend",
                )

    def _game_top_ups(self) -> None:
        """Legitimate: a few quick top-ups at one game or gift card seller."""
        rng = self.rng
        for uid in self._established_users(60):
            user = self.users[uid]
            day = SIM_START + timedelta(days=float(rng.uniform(1, SIM_DAYS - 1)))
            at = self._at_hour(day, rng.normal(user.hour_mu + 4, 3))
            seller = self._random_merchant(("gaming", "gift_cards"))
            for _ in range(int(rng.integers(3, 9))):
                self._add(
                    at=at,
                    kind="pay",
                    payer=uid,
                    payee=seller,
                    amount=int(rng.uniform(200, 3_000)),
                    device=self._device(user, at),
                    pattern="game_top_ups",
                )
                at += timedelta(seconds=float(rng.uniform(20, 240)))

    # --- fraud -------------------------------------------------------------------------

    def _established_users(self, size: int) -> list[int]:
        pool = [u for u in self.person_ids if self.parties[u].created_at < SIM_START]
        return [int(u) for u in self.rng.choice(pool, size=size, replace=False)]

    def account_takeovers(self, victims: int) -> None:
        rng = self.rng
        for k, uid in enumerate(self._established_users(victims)):
            day = SIM_START + timedelta(days=float(rng.uniform(15, SIM_DAYS - 1)))
            hour = rng.uniform(0, 6) if rng.random() < 0.5 else rng.uniform(6, 24)
            at = self._at_hour(day, hour)
            # Mostly the attacker's own device; sometimes the victim's, after a remote
            # access scam or a stolen unlocked phone.
            device = f"atk-{k}" if rng.random() < 0.7 else self._device(self.users[uid], at)
            for _ in range(int(rng.integers(0, 3))):  # tries more than the balance
                self._add(
                    at=at,
                    kind="pay",
                    payer=uid,
                    payee=self._fraud_payee(),
                    fraction=float(rng.uniform(1.2, 2.0)),
                    device=device,
                    label=1,
                    pattern="account_takeover",
                )
                at += timedelta(seconds=float(rng.uniform(30, 300)))
            for _ in range(int(rng.integers(1, 5))):
                self._add(
                    at=at,
                    kind="pay",
                    payer=uid,
                    payee=self._fraud_payee(),
                    fraction=float(rng.uniform(0.2, 0.9)),
                    device=device,
                    label=1,
                    pattern="account_takeover",
                )
                at += timedelta(seconds=float(rng.uniform(60, 600)))

    def _fraud_payee(self) -> int:
        rng = self.rng
        roll = rng.random()
        if roll < 0.6:
            return self.mules[int(rng.integers(0, len(self.mules)))][0]
        if roll < 0.8:
            return self._random_merchant(("gift_cards",))
        return int(rng.choice(self.person_ids))

    def rapid_fire(self, accounts: int) -> None:
        rng = self.rng
        for uid in self._established_users(accounts):
            user = self.users[uid]
            day = SIM_START + timedelta(days=float(rng.uniform(5, SIM_DAYS - 1)))
            at = self._at_hour(day, rng.uniform(0, 24))
            device = f"burst-{uid}" if rng.random() < 0.6 else self._device(user, at)
            sellers = [
                self._random_merchant(("gift_cards", "gaming"))
                for _ in range(int(rng.integers(1, 4)))
            ]
            for _ in range(int(rng.integers(8, 26))):
                self._add(
                    at=at,
                    kind="pay",
                    payer=uid,
                    payee=int(rng.choice(sellers)),
                    amount=int(rng.uniform(300, 8_000)),
                    device=device,
                    label=1,
                    pattern="rapid_fire",
                )
                at += timedelta(seconds=float(rng.uniform(10, 240)))

    def mule_scams(self) -> None:
        rng = self.rng
        for mule, active in self.mules:
            for uid in self._established_users(int(rng.integers(6, 21))):
                user = self.users[uid]
                day = active + timedelta(days=float(rng.uniform(0, 3.5)))
                if day >= self.end:
                    continue
                at = self._at_hour(day, rng.normal(user.hour_mu, 2))
                self._add(
                    at=at,
                    kind="pay",
                    payer=uid,
                    payee=mule,
                    amount=int(rng.lognormal(math.log(60_000), 0.6)),
                    device=self._device(user, at),
                    label=1,
                    pattern="mule_scam",
                )

    # --- replay in time order ------------------------------------------------------------

    def replay(self) -> pd.DataFrame:
        rng = self.rng
        history: dict[int, list[PriorPayment]] = defaultdict(list)
        history_at: dict[int, list[datetime]] = defaultdict(list)
        inbound: dict[int, list[Inbound]] = defaultdict(list)
        inbound_at: dict[int, list[datetime]] = defaultdict(list)
        rows = []
        for event in sorted(self.events):
            if event.kind == "salary":
                self.balances[event.payer] += event.amount
                continue
            payer, payee = self.parties[event.payer], self.parties[event.payee]
            before = self.balances[event.payer]
            amount = event.amount
            if event.fraction is not None:
                amount = max(100, int(event.fraction * before))
            since = bisect.bisect_left(history_at[payer.id], event.at - timedelta(days=90))
            minute = bisect.bisect_left(history_at[payer.id], event.at - timedelta(seconds=60))
            day_ago = bisect.bisect_left(inbound_at[payee.id], event.at - timedelta(days=1))
            features = compute(
                PaymentContext(
                    at=event.at,
                    amount_cents=amount,
                    balance_before_cents=before,
                    payee_id=payee.id,
                    payee_category=payee.category,
                    device_id=event.device,
                    payer_created_at=payer.known_created_at,
                    payee_created_at=payee.known_created_at,
                    payer_history=history[payer.id][since:],
                    payee_inbound=inbound[payee.id][day_ago:],
                )
            )
            failed = amount > before or rng.random() < 0.01
            if not failed:
                self.balances[payer.id] -= amount
                self.balances[payee.id] += amount
                inbound[payee.id].append(Inbound(event.at, payer.id))
                inbound_at[payee.id].append(event.at)
            history[payer.id].append(
                PriorPayment(event.at, amount, payee.id, payee.category, event.device, failed)
            )
            history_at[payer.id].append(event.at)
            rows.append(
                {
                    "timestamp": event.at,
                    "payer_id": payer.id,
                    "payee_id": payee.id,
                    "amount_cents": amount,
                    **features,
                    # Not features: an outcome, and what the 60-second velocity rule sees
                    # (attempts in the minute up to and including this one).
                    "outcome_failed": int(failed),
                    "attempts_60s": len(history_at[payer.id]) - minute,  # this one is appended
                    "pattern": event.pattern,
                    "label": event.label,
                }
            )
        return pd.DataFrame(rows)


def generate(
    seed: int = DEFAULT_SEED,
    n_users: int = 1_500,
    n_merchants: int = 80,
    n_mules: int = 40,
    takeovers: int = 70,
    rapid_fire: int = 35,
) -> pd.DataFrame:
    """Builds the labelled synthetic dataset. The same seed always gives the same rows."""
    sim = _Simulation(seed, n_users, n_merchants, n_mules)
    sim.everyday()
    sim.account_takeovers(takeovers)
    sim.rapid_fire(rapid_fire)
    sim.mule_scams()
    return sim.replay()


def write(path: Path = DATA_PATH, seed: int = DEFAULT_SEED) -> pd.DataFrame:
    frame = generate(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, compression={"method": "gzip", "mtime": 0})
    return frame


if __name__ == "__main__":
    data = write()
    print(f"wrote {len(data):,} synthetic payments to {DATA_PATH}")
    print(data.groupby("pattern")["label"].agg(["count", "sum"]).to_string())
    print(f"fraud share: {data['label'].mean():.2%}")
