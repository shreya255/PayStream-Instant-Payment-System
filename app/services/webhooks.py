"""Webhooks: telling a merchant's server what happened to its payments.

An event is stored once (record_event), with one delivery per endpoint that wants it, in
the event consumer's database transaction. A background job sends the deliveries and
retries failures with growing waits. Delivery is at least once: a receiver must treat a
repeated event id as already handled.

Every request is signed. The header is

    PayStream-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<body>">

keyed with the endpoint's secret. A receiver recomputes it over the raw body, and rejects
old timestamps so a captured request cannot be replayed later (see verify_signature).

Merchants choose the URL, so sending to it could be turned against PayStream's own network
(server-side request forgery). Only https to public addresses is allowed. The name is
resolved here, every address it gives is checked, and the connection goes to the address
that was checked: a name that changes its answer afterwards gains nothing. Redirects are
not followed and response bodies are neither read nor stored.
"""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import (
    DeliveryStatus,
    Merchant,
    WebhookAttempt,
    WebhookDelivery,
    WebhookEndpoint,
    WebhookEvent,
    utcnow,
)

COMPLETED = "payment.completed"
FAILED = "payment.failed"
REFUNDED = "payment.refunded"
FRAUD = "fraud.detected"
TEST = "webhook.test"
EVENT_TYPES = (COMPLETED, FAILED, REFUNDED, FRAUD)

SIGNATURE_HEADER = "PayStream-Signature"
# Wait after each failed try: about nine hours in all, then the delivery is marked failed.
RETRY_WAITS = (30, 120, 600, 1800, 7200, 21600)
MAX_ATTEMPTS = len(RETRY_WAITS) + 1
LEASE = timedelta(seconds=60)
TOLERANCE_SECONDS = 300
ALLOWED_PORTS = {443, 8443}


# --- signing --------------------------------------------------------------------


def new_salt() -> str:
    return secrets.token_hex(16)


def secret_for(endpoint: WebhookEndpoint) -> str:
    digest = hmac.new(
        settings.webhook_signing_key.encode(),
        f"{endpoint.public_id}:{endpoint.secret_salt}".encode(),
        hashlib.sha256,
    ).digest()
    return "whsec_" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _mac(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, timestamp: int | None = None) -> str:
    timestamp = int(time.time()) if timestamp is None else timestamp
    return f"t={timestamp},v1={_mac(secret, timestamp, body)}"


def verify_signature(
    secret: str,
    body: bytes,
    header: str,
    tolerance: int = TOLERANCE_SECONDS,
    now: float | None = None,
) -> bool:
    """What a receiver does. examples/python/webhook_receiver.py is a standalone copy."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        timestamp, given = int(parts["t"]), parts["v1"]
    except (ValueError, KeyError):
        return False
    if abs((time.time() if now is None else now) - timestamp) > tolerance:
        return False
    return hmac.compare_digest(_mac(secret, timestamp, body).encode(), given.encode())


# --- where requests may go ----------------------------------------------------------


class UnsafeUrl(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    path: str
    address: str  # the checked IP address to connect to
    others: tuple[str, ...] = ()  # more checked addresses, for when that one is unreachable

    @property
    def url(self) -> str:
        host = f"[{self.address}]" if ":" in self.address else self.address
        return f"{self.scheme}://{host}:{self.port}{self.path}"

    @property
    def host_header(self) -> str:
        default = 443 if self.scheme == "https" else 80
        name = f"[{self.host}]" if ":" in self.host else self.host
        return name if self.port == default else f"{name}:{self.port}"


# Ranges that can wrap a private IPv4 address inside a public-looking IPv6 one.
_WRAPPERS = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16")]


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif any(ip in net for net in _WRAPPERS):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


Resolver = Callable[[str, int], list[str]]


def resolve(host: str, port: int) -> list[str]:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise UnsafeUrl("The host name could not be found.") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in found))


def check_url(url: str, resolver: Resolver | None = None) -> Target:
    """Raises UnsafeUrl unless the URL is safe to call now. Run before every request."""
    if len(url) > 500 or any(ord(c) <= 32 or ord(c) == 127 for c in url) or "\\" in url:
        raise UnsafeUrl("The URL is not valid.")
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except ValueError as exc:
        raise UnsafeUrl("The URL is not valid.") from exc
    if parts.scheme not in ("https", "http") or not host:
        raise UnsafeUrl("Use a full https:// address.")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrl("The URL must not contain a user name or password.")
    port = port or (443 if parts.scheme == "https" else 80)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")

    # Development only: named local receivers, for trying webhooks on one computer.
    if f"{host}:{port}" in settings.webhook_local_hosts:
        first, *others = (resolver or resolve)(host, port)
        return Target(parts.scheme, host, port, path, first, tuple(others))

    if parts.scheme != "https":
        raise UnsafeUrl("Use an https:// address.")
    if port not in ALLOWED_PORTS:
        raise UnsafeUrl("Use port 443 or 8443.")
    addresses = (resolver or resolve)(host, port)
    if not addresses or not all(is_public(a) for a in addresses):
        raise UnsafeUrl("The address must be on the public internet.")
    return Target(parts.scheme, host, port, path, addresses[0], tuple(addresses[1:]))


# --- recording ----------------------------------------------------------------------


def record_event(
    db: Session,
    merchant: Merchant,
    type_: str,
    data: dict,
    source_event_id: str,
    only: WebhookEndpoint | None = None,
) -> WebhookEvent | None:
    """Stores an event and queues its deliveries. Does not commit. None if the source
    event was already recorded."""
    seen = db.scalar(select(WebhookEvent.id).where(WebhookEvent.source_event_id == source_event_id))
    if seen is not None:
        return None
    now = utcnow()
    public_id = f"evt_{secrets.token_urlsafe(18)}"
    payload = {
        "id": public_id,
        "type": type_,
        "created": now.isoformat(timespec="seconds") + "Z",
        "livemode": False,  # PayStream is a simulation: there is no live mode
        "data": data,
    }
    event = WebhookEvent(
        public_id=public_id,
        merchant_id=merchant.id,
        type=type_,
        payload=json.dumps(payload, separators=(",", ":")),
        source_event_id=source_event_id,
        created_at=now,
    )
    db.add(event)
    db.flush()
    endpoints = [only] if only else endpoints_of(db, merchant.id)
    for endpoint in endpoints:
        if only or (endpoint.active and type_ in endpoint.events.split(",")):
            db.add(WebhookDelivery(event_id=event.id, endpoint_id=endpoint.id))
    return event


def endpoints_of(db: Session, merchant_id: int) -> list[WebhookEndpoint]:
    return list(
        db.scalars(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.merchant_id == merchant_id, WebhookEndpoint.deleted_at.is_(None))
            .order_by(WebhookEndpoint.id)
        )
    )


# --- sending ------------------------------------------------------------------------


@dataclass
class _Job:
    delivery_id: int
    url: str
    secret: str
    event_id: str
    type: str
    body: bytes
    status: int | None = None
    error: str | None = None
    duration_ms: int = 0


async def _post(job: _Job, target: Target, client: httpx.AsyncClient) -> int:
    """Sends to the first checked address that accepts a connection. Only a failed
    connection moves on to the next one: by then nothing has been sent."""
    addresses = (target.address, *target.others)
    for i, address in enumerate(addresses):
        request = client.build_request(
            "POST",
            replace(target, address=address).url,
            content=job.body,
            headers={
                "Host": target.host_header,
                "Content-Type": "application/json",
                "User-Agent": "PayStream-Webhooks/1",
                "PayStream-Event-Id": job.event_id,
                "PayStream-Event-Type": job.type,
                SIGNATURE_HEADER: sign(job.secret, job.body),
            },
            # The certificate must match the name, not the address connected to.
            extensions={"sni_hostname": target.host},
        )
        try:
            response = await client.send(request, stream=True)
        except httpx.ConnectError:
            if i + 1 == len(addresses):
                raise
            continue
        await response.aclose()
        return response.status_code
    raise AssertionError("unreachable")


async def _send(job: _Job, client: httpx.AsyncClient, gate: asyncio.Semaphore) -> None:
    async with gate:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(settings.webhook_timeout_seconds):
                target = await asyncio.to_thread(check_url, job.url)
                job.status = await _post(job, target, client)
            if not 200 <= job.status < 300:
                job.error = f"The server answered {job.status}."
        except UnsafeUrl as exc:
            job.error = str(exc)
        except TimeoutError:
            job.error = "The server took too long to answer."
        except httpx.HTTPError as exc:
            job.error = f"Could not connect ({type(exc).__name__})."
        job.duration_ms = round((time.perf_counter() - started) * 1000)


async def _send_all(jobs: list[_Job]) -> None:
    gate = asyncio.Semaphore(10)
    async with httpx.AsyncClient(
        follow_redirects=False, trust_env=False, timeout=settings.webhook_timeout_seconds
    ) as client:
        await asyncio.gather(*(_send(job, client, gate) for job in jobs))


def deliver_due(limit: int = 50) -> dict[str, int]:
    """Sends every delivery that is due. Rows are leased first, so two workers do not send
    the same one at once, and no database transaction is open while a server is slow."""
    now = utcnow()
    jobs: list[_Job] = []
    with SessionLocal() as db:
        due = db.scalars(
            select(WebhookDelivery)
            .where(
                WebhookDelivery.status == DeliveryStatus.PENDING,
                WebhookDelivery.next_attempt_at <= now,
                or_(WebhookDelivery.claimed_until.is_(None), WebhookDelivery.claimed_until < now),
            )
            .order_by(WebhookDelivery.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for delivery in due:
            endpoint = db.get(WebhookEndpoint, delivery.endpoint_id)
            if endpoint.deleted_at is not None or not endpoint.active:
                delivery.status = DeliveryStatus.FAILED
                delivery.next_attempt_at = None
                continue
            event = db.get(WebhookEvent, delivery.event_id)
            delivery.claimed_until = now + LEASE
            jobs.append(
                _Job(
                    delivery.id,
                    endpoint.url,
                    secret_for(endpoint),
                    event.public_id,
                    event.type,
                    event.payload.encode(),
                )
            )
        db.commit()
    if not jobs:
        return {"delivered": 0, "failed": 0}

    asyncio.run(_send_all(jobs))

    with SessionLocal() as db:
        done = utcnow()
        for job in jobs:
            delivery = db.get(WebhookDelivery, job.delivery_id, with_for_update=True)
            delivery.claimed_until = None
            delivery.attempts += 1
            db.add(
                WebhookAttempt(
                    delivery_id=delivery.id,
                    attempt=delivery.attempts,
                    response_status=job.status,
                    error=job.error and job.error[:200],
                    duration_ms=job.duration_ms,
                )
            )
            if job.error is None:
                delivery.status = DeliveryStatus.SUCCEEDED
                delivery.delivered_at = done
                delivery.next_attempt_at = None
            elif delivery.attempts >= MAX_ATTEMPTS:
                delivery.status = DeliveryStatus.FAILED
                delivery.next_attempt_at = None
            else:
                wait = RETRY_WAITS[delivery.attempts - 1]
                delivery.next_attempt_at = done + timedelta(seconds=wait)
        db.commit()
    failed = sum(j.error is not None for j in jobs)
    return {"delivered": len(jobs) - failed, "failed": failed}


def resend(db: Session, delivery: WebhookDelivery) -> None:
    """Queues a delivery again, at the merchant's request. Same event id, new signature."""
    delivery.status = DeliveryStatus.PENDING
    delivery.next_attempt_at = utcnow()
    db.commit()
