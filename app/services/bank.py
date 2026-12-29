"""The partner bank, simulated. No real bank or network is involved.

The bank processes each payment reference once, so sending the same payment again after
a timeout can never pay twice. Its records are a separate table written in the bank's
own database transactions, so they survive restarts and reconciliation can check them.

Most payments go through at once. Amounts whose cents are one of these always play out
the same way, so every failure path can be demonstrated and tested:

    .61  the bank never receives the payment: calls time out, checks say NOT_FOUND,
         so the payer gets the money back
    .62  the bank pays it but its reply is lost: the call times out, a check finds it
         SETTLED, so the payment completes
    .63  the bank accepts it and settles it later (BANK_DELAY_SECONDS): the payment is
         held until a reconciliation check finds it settled
    .64  the bank is down for BANK_OUTAGE_SECONDS from the first call: the money is
         held, and once the bank answers again, NOT_FOUND gives it back

Any other amount hangs with probability BANK_TIMEOUT_RATE (default 0), reaching the bank
half of those times, like a real network timeout.
"""

import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.models import SimBankPayment, utcnow


class BankStatus(StrEnum):
    SETTLED = "SETTLED"
    PENDING = "PENDING"  # the bank has it and will settle it later
    NOT_FOUND = "NOT_FOUND"


class Bank(Protocol):
    def send(self, txn_id: int, amount_cents: int) -> None:
        """Returns when the bank confirms. Raises TimeoutError or ConnectionError."""

    def status(self, txn_id: int) -> BankStatus:
        """What the bank did with this reference. Raises TimeoutError or ConnectionError."""


class Scenario(StrEnum):
    NORMAL = "NORMAL"
    NEVER_RECEIVED = "NEVER_RECEIVED"
    LOST_REPLY = "LOST_REPLY"
    DELAYED = "DELAYED"
    OUTAGE = "OUTAGE"


SCENARIO_CENTS = {
    61: Scenario.NEVER_RECEIVED,
    62: Scenario.LOST_REPLY,
    63: Scenario.DELAYED,
    64: Scenario.OUTAGE,
}


def scenario_for(amount_cents: int) -> Scenario:
    return SCENARIO_CENTS.get(amount_cents % 100, Scenario.NORMAL)


class SimulatedBank:
    def __init__(self, clock: Callable[[], datetime] = utcnow) -> None:
        self.clock = clock

    @staticmethod
    def _session():
        # The bank's own sessions: they never share a transaction with PayStream's.
        from app.db import SessionLocal

        return SessionLocal()

    @staticmethod
    def _hang() -> None:
        time.sleep(settings.settlement_timeout_seconds * 2)

    def _contact(self, txn_id: int, amount_cents: int, book: bool, settles_in: float = 0):
        """The bank's row for this reference, created on first contact. Booking is
        one-way and happens once: a repeated send changes nothing."""
        now = self.clock()
        with self._session() as db:
            row = db.scalar(select(SimBankPayment).where(SimBankPayment.payment_ref == txn_id))
            if row is None:
                row = SimBankPayment(
                    payment_ref=txn_id,
                    amount_cents=amount_cents,
                    scenario=scenario_for(amount_cents),
                    first_contact_at=now,
                )
                db.add(row)
            if book and not row.booked:
                row.booked = True
                row.settles_at = now + timedelta(seconds=settles_in)
            try:
                db.commit()
            except IntegrityError:  # a concurrent call made the row first
                db.rollback()
                return self._contact(txn_id, amount_cents, book, settles_in)
            return row

    def _down(self, row: SimBankPayment) -> bool:
        if row.scenario != Scenario.OUTAGE:
            return False
        return self.clock() < row.first_contact_at + timedelta(seconds=settings.bank_outage_seconds)

    def send(self, txn_id: int, amount_cents: int) -> None:
        scenario = scenario_for(amount_cents)
        if scenario == Scenario.OUTAGE:
            row = self._contact(txn_id, amount_cents, book=False)
            if self._down(row):
                raise ConnectionError("bank unreachable")
            self._contact(txn_id, amount_cents, book=True)
        elif scenario == Scenario.NEVER_RECEIVED:
            self._contact(txn_id, amount_cents, book=False)
            self._hang()
        elif scenario == Scenario.LOST_REPLY:
            self._contact(txn_id, amount_cents, book=True)
            self._hang()
        elif scenario == Scenario.DELAYED:
            self._contact(txn_id, amount_cents, book=True, settles_in=settings.bank_delay_seconds)
            self._hang()
        else:
            hang = random.random() < settings.bank_timeout_rate
            self._contact(txn_id, amount_cents, book=not hang or random.random() < 0.5)
            if hang:
                self._hang()

    def status(self, txn_id: int) -> BankStatus:
        with self._session() as db:
            row = db.scalar(select(SimBankPayment).where(SimBankPayment.payment_ref == txn_id))
        if row is not None and self._down(row):
            raise ConnectionError("bank unreachable")
        if row is None or not row.booked:
            return BankStatus.NOT_FOUND
        if row.settles_at is not None and row.settles_at > self.clock():
            return BankStatus.PENDING
        return BankStatus.SETTLED


_bank = SimulatedBank()


def get_bank() -> Bank:
    return _bank
