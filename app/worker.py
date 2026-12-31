"""Celery: runs PayStream's background jobs outside the API process.

    celery -A app.worker worker --loglevel=INFO      # runs the jobs
    celery -A app.worker beat --loglevel=INFO        # schedules them

Redis is the broker. Each task only calls the matching job in app.jobs, which is
idempotent and holds a lock while it runs, so an overlapping or repeated run is harmless.
A task that raises is retried with exponential backoff; acks_late means a worker that dies
mid-task leaves it for another worker.
"""

from celery import Celery

from app import jobs
from app.config import settings

celery_app = Celery("paystream", broker=settings.redis_url or "memory://")
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    timezone="UTC",
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "publish-outbox": {"task": "paystream.publish_outbox", "schedule": 2.0},
        "reconcile-due": {
            "task": "paystream.reconcile_due",
            "schedule": max(5.0, settings.reconcile_interval_seconds),
        },
        "release-fraud-holds": {
            "task": "paystream.release_fraud_holds",
            "schedule": max(5.0, settings.fraud_hold_check_interval_seconds),
        },
        "retry-dead-letters": {"task": "paystream.retry_dead_letters", "schedule": 60.0},
        "deliver-notifications": {"task": "paystream.deliver_notifications", "schedule": 60.0},
        "deliver-webhooks": {
            "task": "paystream.deliver_webhooks",
            "schedule": max(2.0, settings.webhook_delivery_interval_seconds),
        },
        "maintenance": {"task": "paystream.maintenance", "schedule": 3600.0},
    },
)

_RETRY = dict(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=2,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=5,
)


@celery_app.task(name="paystream.publish_outbox", **_RETRY)
def publish_outbox(self) -> dict:
    return jobs.run_job("publish_outbox")


@celery_app.task(name="paystream.reconcile_due", **_RETRY)
def reconcile_due(self) -> dict:
    return jobs.run_job("reconcile_due")


@celery_app.task(name="paystream.release_fraud_holds", **_RETRY)
def release_fraud_holds(self) -> dict:
    return jobs.run_job("release_fraud_holds")


@celery_app.task(name="paystream.retry_dead_letters", **_RETRY)
def retry_dead_letters(self) -> dict:
    return jobs.run_job("retry_dead_letters")


@celery_app.task(name="paystream.deliver_notifications", **_RETRY)
def deliver_notifications(self) -> dict:
    return jobs.run_job("deliver_notifications")


@celery_app.task(name="paystream.deliver_webhooks", **_RETRY)
def deliver_webhooks(self) -> dict:
    return jobs.run_job("deliver_webhooks")


@celery_app.task(name="paystream.maintenance", **_RETRY)
def maintenance(self) -> dict:
    return jobs.run_job("maintenance")
