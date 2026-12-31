"""Background jobs. Each is idempotent and safe to run on several workers at once: a
lock in the shared store lets one run at a time, and each step re-checks the database
under row locks before changing anything.

They run either in the API process (RUN_JOBS_IN_PROCESS, the default for development)
or under Celery (app.worker), which Docker Compose uses.
"""

import logging
import threading
import time
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import delete, select

from app.config import settings
from app.db import SessionLocal
from app.events import outbox
from app.events.consumers import retry_dead_letter
from app.events.publisher import publish_outbox
from app.infra.store import store
from app.models import ApiErrorLog, DeadLetter, ProcessedEvent, RefreshToken, utcnow
from app.services import notifications, risk, settlement, webhooks
from app.services.bank import get_bank

log = logging.getLogger("paystream.jobs")
KEEP_API_ERRORS = timedelta(days=30)
KEEP_PROCESSED = timedelta(days=14)  # longer than Kafka keeps messages by default


def reconcile_due() -> dict[str, int]:
    """Checks every payment that is due a check; see settlement.due_for_check."""
    bank = get_bank()
    counts: dict[str, int] = {}
    with SessionLocal() as db:
        ids = settlement.due_for_check(db)
        db.commit()
        for txn_id in ids:
            try:
                status = settlement.reconcile(db, txn_id, bank).status
            except Exception:
                db.rollback()
                log.exception("reconciliation of transaction %s failed", txn_id)
                status = "ERROR"
            counts[status] = counts.get(status, 0) + 1
    return counts


def release_fraud_holds() -> dict[str, int]:
    """Moves on payments the fraud check held once their time is up: timed holds go to
    the bank, unconfirmed or undecided ones go back to the payer."""
    with SessionLocal() as db:
        return risk.release_due(db, get_bank())


def retry_dead_letters() -> dict[str, int]:
    """Gives each open dead letter another go, with backoff, up to a limit."""
    now = utcnow()
    counts = {"retried": 0, "resolved": 0}
    with SessionLocal() as db:
        letters = db.scalars(
            select(DeadLetter)
            .where(DeadLetter.resolved_at.is_(None))
            .where(
                DeadLetter.attempts
                < settings.consumer_max_attempts + settings.dead_letter_max_retries
            )
            .order_by(DeadLetter.id)
            .limit(50)
        ).all()
        for letter in letters:
            retries = letter.attempts - settings.consumer_max_attempts
            wait = timedelta(seconds=min(60 * 2 ** max(0, retries), 3600))
            if letter.last_retry_at and letter.last_retry_at + wait > now:
                continue
            counts["retried"] += 1
            if retry_dead_letter(db, letter) in ("processed", "duplicate"):
                counts["resolved"] += 1
    return counts


def deliver_notifications() -> dict[str, int]:
    """Retries email copies that failed earlier. Nothing to do without SMTP."""
    sent = 0
    with SessionLocal() as db:
        ids = notifications.undelivered_email_ids(db)
        db.commit()
        for notification_id in ids:
            notifications.email_copy(db, notification_id)
            sent += 1
    return {"tried": sent}


def deliver_webhooks() -> dict[str, int]:
    """Sends the merchant webhooks that are due, first tries and retries alike."""
    return webhooks.deliver_due()


def maintenance() -> dict[str, int]:
    """Removes what has outlived its purpose. Never touches money or history."""
    now = utcnow()
    with SessionLocal() as db:
        processed = db.execute(
            delete(ProcessedEvent).where(ProcessedEvent.processed_at < now - KEEP_PROCESSED)
        ).rowcount
        tokens = db.execute(
            delete(RefreshToken).where(RefreshToken.expires_at < now - timedelta(days=1))
        ).rowcount
        errors = db.execute(
            delete(ApiErrorLog).where(ApiErrorLog.created_at < now - KEEP_API_ERRORS)
        ).rowcount
        db.commit()
    return {
        "processed_events_removed": processed,
        "expired_tokens_removed": tokens,
        "api_errors_removed": errors,
    }


JOBS: dict[str, tuple[Callable[[], dict], Callable[[], float]]] = {
    "publish_outbox": (publish_outbox, lambda: settings.outbox_publish_interval_seconds),
    "reconcile_due": (reconcile_due, lambda: settings.reconcile_interval_seconds),
    "release_fraud_holds": (
        release_fraud_holds,
        lambda: settings.fraud_hold_check_interval_seconds,
    ),
    "retry_dead_letters": (retry_dead_letters, lambda: 60),
    "deliver_notifications": (deliver_notifications, lambda: 60),
    "deliver_webhooks": (deliver_webhooks, lambda: settings.webhook_delivery_interval_seconds),
    "maintenance": (maintenance, lambda: 3600),
}


def run_job(name: str) -> dict:
    """Runs one job unless another worker is already running it. Records the outcome."""
    fn, _ = JOBS[name]
    started = time.monotonic()
    with store.lock(f"job:{name}", ttl=300) as mine:
        if not mine:
            return {"skipped": "already running elsewhere"}
        try:
            result = fn()
        except Exception as exc:
            _note(name, "failed", started, error=type(exc).__name__)
            raise
    _note(name, "ok", started, result=result)
    return result


def _note(name: str, outcome: str, started: float, **extra) -> None:
    store.cache_set(
        f"job:{name}:last",
        {
            "outcome": outcome,
            "at": utcnow().isoformat() + "Z",
            "seconds": round(time.monotonic() - started, 3),
            **extra,
        },
        ttl=86400,
    )
    if outcome == "failed":
        failures = (store.cache_get(f"job:{name}:failures") or 0) + 1
        store.cache_set(f"job:{name}:failures", failures, ttl=86400)


def status() -> dict[str, dict]:
    return {
        name: {
            "last": store.cache_get(f"job:{name}:last"),
            "failures_today": store.cache_get(f"job:{name}:failures") or 0,
            "every_seconds": interval(),
        }
        for name, (_, interval) in JOBS.items()
    }


class Scheduler:
    """Runs the jobs on threads inside the API process. The outbox publisher has its own
    thread and wakes as soon as a commit adds events. Webhooks have one too, because they
    wait on other people's servers. The rest share a thread."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        self.threads = [
            threading.Thread(target=self._publisher, name="outbox-publisher", daemon=True),
            threading.Thread(target=self._webhooks, name="webhooks", daemon=True),
            threading.Thread(target=self._others, name="jobs", daemon=True),
        ]
        for t in self.threads:
            t.start()

    def shutdown(self) -> None:
        self.stop.set()
        outbox.wake.set()

    def _safe(self, name: str) -> None:
        try:
            run_job(name)
        except Exception:
            log.exception("job %s failed", name)

    def _publisher(self) -> None:
        while not self.stop.is_set():
            outbox.wake.clear()
            self._safe("publish_outbox")
            outbox.wake.wait(max(0.1, settings.outbox_publish_interval_seconds))

    def _webhooks(self) -> None:
        while not self.stop.wait(max(0.5, settings.webhook_delivery_interval_seconds)):
            self._safe("deliver_webhooks")

    def _others(self) -> None:
        own_thread = ("publish_outbox", "deliver_webhooks")
        due = {name: time.monotonic() + 5 for name in JOBS if name not in own_thread}
        while not self.stop.wait(1):
            for name in due:
                every = JOBS[name][1]()
                if every > 0 and time.monotonic() >= due[name]:
                    self._safe(name)
                    due[name] = time.monotonic() + every
