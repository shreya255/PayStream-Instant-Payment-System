"""The admin overview, suspending people and businesses, and who may do it."""

import pytest
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.db import SessionLocal
from app.models import Account, AuditLog, RiskAction, Role, Status, Transaction, User, utcnow
from app.services import ledger, lifecycle, risk
from tests.conftest import (
    PASSWORD,
    PIN,
    add_user,
    balance,
    headers_for,
    instant_bank,
    pay,
    send,
)
from tests.test_merchant import new_session, pay_session, shop  # noqa: F401  (fixture)

REASON = {"reason": "chargeback investigation"}


def user_id(account_id):
    with SessionLocal() as db:
        return db.get(Account, account_id).user_id


@pytest.fixture
def root(accounts):
    return headers_for(add_user("root", role=Role.ADMIN))


def test_only_administrators(client, accounts):
    analyst = headers_for(add_user("ana", role=Role.FRAUD_ANALYST))
    uid = user_id(accounts[1])
    for head in ({}, analyst):  # {} keeps alice, an ordinary user
        assert client.get("/api/v1/admin/overview", headers=head).status_code == 403
        assert client.get("/api/v1/admin/users", headers=head).status_code == 403
        assert client.get("/api/v1/admin/merchants", headers=head).status_code == 403
        refused = client.post(f"/api/v1/admin/users/{uid}/suspend", json=REASON, headers=head)
        assert refused.status_code == 403
        refused = client.post("/api/v1/admin/merchants/mer_x/suspend", json=REASON, headers=head)
        assert refused.status_code == 403
    with SessionLocal() as db:
        denied = db.scalars(select(AuditLog).where(AuditLog.outcome == "denied")).all()
    assert len(denied) == 10


def test_suspension_stops_everything_and_can_be_undone(client, anon, accounts, root):
    alice, bob = accounts
    session = {"email": "alice@test.example.com", "password": PASSWORD}
    signed_in = anon.post("/api/v1/auth/login", json=session)
    token = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    url = f"/api/v1/admin/users/{user_id(alice)}"

    assert client.post(f"{url}/suspend", json={"reason": " "}, headers=root).status_code == 422
    row = client.post(f"{url}/suspend", json=REASON, headers=root).json()
    assert row["suspended_at"] and row["suspended_reason"] == REASON["reason"]

    assert anon.get("/api/v1/me", headers=token).status_code in (401, 403)
    assert anon.post("/api/v1/auth/login", json=session).status_code == 403
    wrong = {**session, "password": "wrong-password-1"}
    assert anon.post("/api/v1/auth/login", json=wrong).status_code == 401  # reveals nothing
    refresh = anon.post("/api/v1/auth/refresh", headers={"X-Requested-With": "paystream-web"})
    assert refresh.status_code in (401, 403)
    # The old token is dead (401); one made after the suspension is refused (403).
    assert pay(client, "bob", 100, "s1").status_code == 401
    client.headers.update(headers_for(alice))
    assert pay(client, "bob", 100, "s1").status_code in (401, 403)
    assert send(client, alice, bob, 100, "s2").status_code in (401, 403)
    # Nobody can pay them either.
    carol = headers_for(add_user("carol", 5_000))
    body = {"to_handle": "alice", "amount_cents": 100, "pin": PIN}
    refused = anon.post("/api/v1/payments", json=body, headers={**carol, "Idempotency-Key": "s3"})
    assert refused.status_code == 422
    assert balance(alice) == 10_000

    client.post(f"{url}/reinstate", json=REASON, headers=root)
    assert anon.post("/api/v1/auth/login", json=session).status_code == 200
    with SessionLocal() as db:
        actions = db.scalars(select(AuditLog.action).where(AuditLog.target_type == "user")).all()
    assert actions == ["admin.user_suspend", "admin.user_reinstate"]


def test_administrators_cannot_be_suspended(client, accounts, root):
    other = user_id(add_user("root2", role=Role.ADMIN))
    refused = client.post(f"/api/v1/admin/users/{other}/suspend", json=REASON, headers=root)
    assert refused.status_code == 403
    assert (
        client.post("/api/v1/admin/users/999/suspend", json=REASON, headers=root).status_code == 404
    )


def test_a_held_payment_of_a_suspended_person_goes_back(client, accounts, root):
    """Its timed hold must not send the money on once the account is frozen."""
    alice, bob = accounts
    pay(client, "bob", 100, "warm-up")
    from app.schemas import TransferRequest
    from app.services import transfers

    with SessionLocal() as db:
        req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_cents=5_000)
        txn, _ = transfers.reserve(db, "held", req)
        txn = db.get(Transaction, txn.id, with_for_update=True)
        txn.risk_action, txn.hold_until = RiskAction.HOLD, utcnow()
        lifecycle.transition(db, txn, Status.ON_HOLD, reason="held", actor="risk")
        db.commit()
        db.execute(update(User).where(User.full_name == "alice").values(suspended_at=utcnow()))
        db.commit()
        assert risk.release_due(db, instant_bank)["returned"] == 1
        assert ledger.verify(db).balanced
    assert (balance(alice), balance(bob)) == (9_900, 100)


def test_suspending_a_business(client, anon, accounts, root, shop):  # noqa: F811
    alice, _ = accounts
    session = new_session(anon, shop)
    paid = new_session(anon, shop, key="paid")
    txn = pay_session(anon, paid["id"], alice).json()
    mid = client.get("/api/v1/admin/merchants", headers=root).json()[0]
    assert (mid["sales"], mid["sales_cents"]) == (1, 1_250)
    done = client.post(f"/api/v1/admin/merchants/{mid['id']}/suspend", json=REASON, headers=root)
    assert done.json()["status"] == "suspended"

    assert anon.get(f"/api/v1/checkout/{session['id']}").json()["available"] is False
    assert pay_session(anon, session["id"], alice).status_code == 422
    assert anon.get("/api/v1/gateway/payment_intents", headers=shop["api"]).status_code == 403
    settle = anon.post(
        "/api/v1/merchant/settlements",
        json={"amount_cents": 100, "pin": PIN},
        headers={**shop["head"], "Idempotency-Key": "s"},
    )
    assert settle.status_code == 403
    refund = f"/api/v1/merchant/payments/{txn['id']}/refund"
    assert anon.post(refund, json={"pin": PIN}, headers=shop["head"]).status_code == 200
    assert balance(alice) == 10_000


def test_overview_counts_and_user_search(client, accounts, root):
    pay(client, "bob", 1_000, "o1")
    pay(client, "bob", 2_000, "o2")
    o = client.get("/api/v1/admin/overview", headers=root).json()
    assert (o["users"], o["completed"], o["volume_cents"]) == (3, 2, 3_000)
    assert (o["active_wallets"], o["failed"], o["pending"], o["merchants"]) == (2, 0, 0, 0)
    found = client.get("/api/v1/admin/users?q=@bo", headers=root).json()
    assert [u["handle"] for u in found["items"]] == ["bob"] and found["total"] == 1
    assert client.get("/api/v1/admin/users?q=%25", headers=root).json()["total"] == 0
    assert client.get("/api/v1/admin/users?status=suspended", headers=root).json()["total"] == 0


def test_the_old_transfer_endpoint_needs_the_pin(client, accounts, monkeypatch):
    alice, bob = accounts
    body = {"from_account_id": alice, "to_account_id": bob, "amount_cents": 100}
    head = {"Idempotency-Key": "old"}
    assert client.post("/transfers", json=body, headers=head).status_code == 403
    wrong = {**head, "X-Transaction-Pin": "0000"}
    assert client.post("/transfers", json=body, headers=wrong).status_code == 403
    assert balance(alice) == 10_000
    monkeypatch.setattr(settings, "transfers_require_pin", False)
    assert client.post("/transfers", json=body, headers=head).status_code == 201


def test_validation_errors_do_not_echo_what_was_sent(client):
    resp = client.post(
        "/api/v1/payments",
        json={"to_handle": "bob", "amount_cents": 1, "pin": "secret-pin"},
        headers={"Idempotency-Key": "x"},
    )
    assert resp.status_code == 422 and "secret-pin" not in resp.text


def test_suspension_closes_live_connections(client, accounts, root):
    ticket = client.post("/api/v1/notifications/ws-ticket").json()["ticket"]
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(f"/api/v1/notifications/ws?ticket={ticket}") as ws:
            assert ws.receive_json()["type"] == "hello"
            url = f"/api/v1/admin/users/{user_id(accounts[0])}/suspend"
            assert client.post(url, json=REASON, headers=root).status_code == 200
            ws.receive_json()
    assert closed.value.code == 4401
