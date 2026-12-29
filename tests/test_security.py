"""Audit log, request ids, one error format, admin-only routes, and secrets kept out of
logs and audit records."""

import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.main import app
from app.models import Account, AuditLog, Role
from tests.conftest import PASSWORD, PIN, add_user, headers_for, pay

ADMIN_ROUTES = [
    ("GET", "/api/v1/admin/review"),
    ("GET", "/api/v1/admin/reconciliation"),
    ("GET", "/api/v1/admin/ledger/verify"),
    ("GET", "/api/v1/admin/dead-letters"),
    ("GET", "/api/v1/admin/audit"),
    ("GET", "/api/v1/admin/system"),
    ("GET", "/api/v1/admin/transactions/1"),
    ("POST", "/api/v1/admin/transactions/1/reconcile"),
    ("POST", "/api/v1/admin/dead-letters/1/retry"),
]


def _audit() -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).order_by(AuditLog.id)))


def test_admin_routes_refuse_users_and_strangers(client, accounts):
    stranger = TestClient(app)
    for method, path in ADMIN_ROUTES:
        assert stranger.request(method, path).status_code == 401, path
        assert client.request(method, path).status_code == 403, path
    denied = [a for a in _audit() if a.action == "admin.access_denied"]
    assert len(denied) == len(ADMIN_ROUTES)
    admin = headers_for(add_user("root", role=Role.ADMIN))
    system = client.get("/api/v1/admin/system", headers=admin).json()
    assert system["store"] == "memory" and system["event_bus"] == "memory"


def test_security_events_are_audited_without_secrets(anon, client, accounts):
    alice, bob = accounts
    anon.post(
        "/api/v1/auth/login", json={"email": "alice@test.example.com", "password": "wrong-one!"}
    )
    anon.post("/api/v1/auth/login", json={"email": "alice@test.example.com", "password": PASSWORD})
    pay(client, "bob", 300, "a1", pin="0000")
    txn = pay(client, "bob", 300, "a2").json()["id"]
    client.post(f"/api/v1/transactions/{txn}/refund", json={"pin": PIN}, headers=headers_for(bob))
    client.put("/api/v1/me/pin", json={"pin": "5555", "password": "not-my-password"})

    rows = _audit()
    seen = [(a.action, a.outcome) for a in rows]
    for expected in [
        ("auth.login", "failed"),
        ("auth.login", "success"),
        ("payment.pin_rejected", "denied"),
        ("payment.submit", "success"),
        ("payment.refund", "success"),
        ("profile.pin_change", "denied"),
    ]:
        assert expected in seen, expected
    payment = next(a for a in rows if a.action == "payment.submit")
    assert payment.target_id == str(txn) and payment.ip and payment.correlation_id
    assert json.loads(payment.details)["amount_cents"] == 300

    stored = " ".join(f"{a.details} {a.target_id}" for a in rows)
    for secret in (PASSWORD, "wrong-one!", PIN, "0000", "5555", "not-my-password"):
        assert secret not in stored

    admin = headers_for(add_user("root", role=Role.ADMIN))
    page = client.get("/api/v1/admin/audit?action=payment.", headers=admin).json()
    assert {i["action"] for i in page["items"]} == {
        "payment.pin_rejected",
        "payment.submit",
        "payment.refund",
    }
    assert all(i["actor"].endswith("@test.example.com") for i in page["items"])

    # Signing out is attributed to the person, found through their refresh token.
    anon.post("/api/v1/auth/logout", headers={"X-Requested-With": "paystream-web"})
    logout = next(a for a in _audit() if a.action == "auth.logout")
    with SessionLocal() as db:
        assert logout.actor_user_id == db.get(Account, alice).user_id


def test_every_response_carries_a_request_id(anon):
    mine = anon.get("/health/live", headers={"X-Request-ID": "checkout-7f3a9c21"})
    assert mine.headers["X-Request-ID"] == "checkout-7f3a9c21"
    for bad in ("short", "has spaces in it!", "x" * 65, "<script>alert(1)</script>"):
        given = anon.get("/health/live", headers={"X-Request-ID": bad}).headers["X-Request-ID"]
        assert given != bad and len(given) == 32  # replaced with our own
    assert anon.get("/health/live").headers["X-Request-ID"]


def test_errors_share_one_shape(client):
    missing = client.get("/api/v1/transactions/999999")
    assert missing.status_code == 404
    body = missing.json()
    assert body["detail"] == body["error"]["message"]  # older clients keep reading detail
    assert body["error"]["code"] == "not_found"
    assert body["error"]["request_id"] == missing.headers["X-Request-ID"]

    invalid = client.post(
        "/api/v1/payments",
        json={"to_handle": "bob", "amount_cents": -5, "pin": PIN},
        headers={"Idempotency-Key": "bad"},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_request"
    assert invalid.json()["error"]["message"].startswith("amount_cents")
    assert isinstance(invalid.json()["detail"], list)

    assert TestClient(app).get("/api/v1/me").json()["error"]["code"] == "unauthenticated"


def test_logs_never_contain_credentials_or_tickets(anon, client, accounts, caplog):
    logger = logging.getLogger("paystream")
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.DEBUG, logger="paystream")
    try:
        login = anon.post(
            "/api/v1/auth/login", json={"email": "alice@test.example.com", "password": PASSWORD}
        )
        token = login.json()["access_token"]
        pay(client, "bob", 100, "log", pin=PIN)
        ticket = client.post("/api/v1/notifications/ws-ticket").json()["ticket"]
        with client.websocket_connect(f"/api/v1/notifications/ws?ticket={ticket}") as ws:
            ws.receive_json()
        anon.get("/api/v1/transactions?q=secret-search-term")
    finally:
        logger.removeHandler(caplog.handler)

    logged = "\n".join(r.getMessage() + str(getattr(r, "path", "")) for r in caplog.records)
    assert "POST /api/v1/payments 201" in logged  # requests are logged...
    for secret in (
        PASSWORD,
        PIN,
        token,
        ticket,
        login.cookies.get("ps_refresh"),
        "secret-search-term",
    ):
        assert secret and secret not in logged  # ...but not what was in them


@pytest.mark.parametrize("path", ["/api/v1/notifications", "/api/v1/notifications/unread-count"])
def test_notification_routes_need_a_session(anon, path):
    assert anon.get(path).status_code == 401
