"""In-app notifications: history, unread counts, read state, and an optional email copy."""

import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.events import schemas
from app.events.outbox import enqueue
from app.models import Notification, User, utcnow

log = logging.getLogger("paystream.notifications")

# Which preference switches each kind off.
PAYMENT_KINDS = {
    "payment_sent",
    "money_received",
    "payment_failed",
    "payment_pending",
    "refund_received",
    "refund_sent",
    "funds_added",
    "budget_alert",
}
SECURITY_KINDS = {"suspicious_payment", "payment_flagged"}
EMAIL_ATTEMPTS = 5


def wanted(user: User, kind: str) -> bool:
    if kind in PAYMENT_KINDS:
        return user.notify_payments
    if kind in SECURITY_KINDS:
        return user.notify_security or kind == "payment_flagged"  # admins' alerts always
    return True


def create(
    db: Session,
    user: User,
    kind: str,
    title: str,
    body: str,
    *,
    transaction_id: int | None,
    dedupe_key: str,
) -> Notification | None:
    """Adds a notification unless the user switched that kind off. Does not commit."""
    if not wanted(user, kind):
        return None
    row = Notification(
        user_id=user.id,
        kind=kind,
        title=title[:120],
        body=body[:300],
        transaction_id=transaction_id,
        dedupe_key=dedupe_key[:100],
    )
    db.add(row)
    db.flush()
    enqueue(
        db,
        schemas.NOTIFICATION_REQUESTED,
        user.id,
        schemas.NotificationRequestedData(notification_id=row.id, user_id=user.id, kind=kind),
    )
    return row


def as_message(n: Notification) -> dict:
    return {
        "type": "notification",
        "notification": {
            "id": n.id,
            "kind": n.kind,
            "title": n.title,
            "body": n.body,
            "transaction_id": n.transaction_id,
            "created_at": n.created_at.isoformat() + "Z",
            "read": n.read_at is not None,
        },
    }


def unread_count(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )


def page(db: Session, user_id: int, unread_only: bool, before_id: int | None, limit: int):
    query = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    if before_id:
        query = query.where(Notification.id < before_id)
    return list(db.scalars(query.order_by(Notification.id.desc()).limit(limit)))


def own(db: Session, user_id: int, notification_id: int) -> Notification | None:
    n = db.get(Notification, notification_id)
    return n if n is not None and n.user_id == user_id else None


def mark_all_read(db: Session, user_id: int) -> int:
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    db.commit()
    return result.rowcount


# --- email --------------------------------------------------------------------


def email_enabled() -> bool:
    return bool(settings.smtp_host)


def send_email(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = f"PayStream: {subject}"
    msg.set_content(
        f"{body}\n\nThis is a simulated payment app; no real money moved.\n"
        "You can change which notifications you get in Settings."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        smtp.send_message(msg)


def email_copy(db: Session, notification_id: int) -> None:
    """Sends the email copy of one notification, once. Commits its own progress."""
    if not email_enabled():
        return
    n = db.get(Notification, notification_id, with_for_update=True, populate_existing=True)
    if n is None or n.emailed_at is not None or n.email_attempts >= EMAIL_ATTEMPTS:
        db.commit()
        return
    to = db.scalar(select(User.email).where(User.id == n.user_id))
    n.email_attempts += 1
    db.commit()  # count the try before the network call
    try:
        send_email(to, n.title, n.body)
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("email for notification %s failed: %s", n.id, type(exc).__name__)
        return
    n.emailed_at = utcnow()
    db.commit()


def undelivered_email_ids(db: Session, limit: int = 100) -> list[int]:
    if not email_enabled():
        return []
    return list(
        db.scalars(
            select(Notification.id)
            .where(Notification.emailed_at.is_(None), Notification.email_attempts > 0)
            .where(Notification.email_attempts < EMAIL_ATTEMPTS)
            .order_by(Notification.id)
            .limit(limit)
        )
    )
