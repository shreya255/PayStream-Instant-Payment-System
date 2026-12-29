"""Notifications: what creates them, history and read state, privacy, and the live
WebSocket."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.db import SessionLocal
from app.events.publisher import drain
from app.main import app
from app.models import Account, Notification, Role, User
from app.schemas import TransferRequest
from app.seed import seed
from app.services import transfers
from app.services.settlement import BankStatus
from tests.conftest import PIN, add_user, headers_for, pay


def _kinds(account_id: int) -> list[str]:
    with SessionLocal() as db:
        user_id = db.get(Account, account_id).user_id
        return sorted(db.scalars(select(Notification.kind).where(Notification.user_id == user_id)))


class Bank:
    def __init__(self, answer):
        self.answer = answer

    def send(self, *_):
        raise TimeoutError

    def status(self, _):
        if self.answer is None:
            raise ConnectionError
        return self.answer


def _submit(src, dst, cents, key, bank):
    with SessionLocal() as db:
        req = TransferRequest(from_account_id=src, to_account_id=dst, amount_cents=cents)
        return transfers.submit(db, key, req, bank)[0]


def test_each_payment_outcome_notifies_the_right_people(client, accounts, monkeypatch):
    alice, bob = accounts
    root = add_user("root", role=Role.ADMIN)
    with SessionLocal() as db:
        seed(db)

    pay(client, "bob", 500, "n1")  # sent / received
    _submit(alice, bob, 300, "n2", Bank(BankStatus.NOT_FOUND))  # failed, money back
    _submit(alice, bob, 200, "n3", Bank(None))  # waiting on the bank
    client.post(
        "/api/v1/wallet/top-up", json={"amount_cents": 1_000}, headers={"Idempotency-Key": "n4"}
    )
    received = pay(client, "bob", 400, "n5").json()["id"]
    bob_h = headers_for(bob)
    client.post(f"/api/v1/transactions/{received}/refund", json={"pin": PIN}, headers=bob_h)
    # Rules only: the amount rule gives 40 points, a medium risk, so the payment waits
    # for alice to confirm it.
    monkeypatch.setattr(settings, "fraud_screening_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_enabled", False)
    monkeypatch.setattr(settings, "fraud_amount_threshold_cents", 1_000)
    held = pay(client, "bob", 2_000, "n6").json()
    assert held["status"] == "ON_HOLD"
    drain()

    assert _kinds(alice) == sorted(
        [
            "payment_sent",
            "payment_failed",
            "payment_pending",
            "funds_added",
            "payment_sent",
            "refund_received",
            "suspicious_payment",
        ]
    )
    assert _kinds(bob) == sorted(["money_received", "money_received", "refund_sent"])
    assert _kinds(root) == ["payment_flagged"]


def test_history_unread_counts_and_read_state(client, accounts):
    alice, bob = accounts
    for i in range(3):
        pay(client, "bob", 100 + i, f"h{i}")
    drain()
    bob_h = headers_for(bob)

    page = client.get("/api/v1/notifications?limit=2", headers=bob_h).json()
    assert page["unread"] == 3
    assert [n["read"] for n in page["items"]] == [False, False]
    assert "$1.02" in page["items"][0]["body"]  # newest first
    older = client.get(
        f"/api/v1/notifications?limit=2&before_id={page['next_before_id']}", headers=bob_h
    ).json()
    assert len(older["items"]) == 1 and older["next_before_id"] is None

    first = page["items"][0]["id"]
    marked = client.patch(f"/api/v1/notifications/{first}", json={"read": True}, headers=bob_h)
    assert marked.json()["read"] is True
    assert client.get("/api/v1/notifications/unread-count", headers=bob_h).json() == {"unread": 2}
    client.patch(f"/api/v1/notifications/{first}", json={"read": False}, headers=bob_h)
    assert client.get("/api/v1/notifications/unread-count", headers=bob_h).json() == {"unread": 3}
    unread = client.get("/api/v1/notifications?unread_only=true", headers=bob_h).json()
    assert len(unread["items"]) == 3

    assert client.post("/api/v1/notifications/read-all", headers=bob_h).json() == {"unread": 0}
    # Alice can't see or change Bob's.
    assert client.patch(f"/api/v1/notifications/{first}", json={"read": False}).status_code == 404
    assert all(
        n["kind"] == "payment_sent" for n in client.get("/api/v1/notifications").json()["items"]
    )


def test_switched_off_notifications_are_not_created(client, accounts):
    alice, bob = accounts
    with SessionLocal() as db:
        user_id = db.get(Account, bob).user_id
        db.execute(update(User).where(User.id == user_id).values(notify_payments=False))
        db.commit()
    pay(client, "bob", 100, "off")
    drain()
    assert _kinds(bob) == []
    assert _kinds(alice) == ["payment_sent"]


# --- the live socket ----------------------------------------------------------------------


def _ticket(client, headers=None) -> str:
    resp = client.post("/api/v1/notifications/ws-ticket", headers=headers)
    assert resp.status_code == 200
    return resp.json()["ticket"]


def test_the_socket_needs_a_fresh_ticket(client, accounts):
    anon = TestClient(app)  # signed out
    with pytest.raises(WebSocketDisconnect) as closed:
        with anon.websocket_connect("/api/v1/notifications/ws?ticket=made-up") as ws:
            ws.receive_json()
    assert closed.value.code == 4401

    ticket = _ticket(client)
    with client.websocket_connect(f"/api/v1/notifications/ws?ticket={ticket}") as ws:
        assert ws.receive_json() == {"type": "hello", "unread": 0}
        ws.send_text("ping")
        assert ws.receive_text() == "pong"
    with pytest.raises(WebSocketDisconnect):  # a ticket works once
        with anon.websocket_connect(f"/api/v1/notifications/ws?ticket={ticket}") as ws:
            ws.receive_json()
    assert anon.post("/api/v1/notifications/ws-ticket").status_code == 401


def test_money_received_is_pushed_live_only_to_the_recipient(client, accounts):
    alice, bob = accounts
    bob_ticket = _ticket(client, headers_for(bob))
    alice_ticket = _ticket(client)
    with (
        client.websocket_connect(f"/api/v1/notifications/ws?ticket={bob_ticket}") as bob_ws,
        client.websocket_connect(f"/api/v1/notifications/ws?ticket={alice_ticket}") as alice_ws,
    ):
        assert bob_ws.receive_json()["type"] == "hello"
        assert alice_ws.receive_json()["type"] == "hello"
        pay(client, "bob", 1_234, "live")
        drain()
        pushed = bob_ws.receive_json()
        assert pushed["type"] == "notification"
        assert pushed["notification"]["kind"] == "money_received"
        assert "$12.34" in pushed["notification"]["body"]
        mine = alice_ws.receive_json()
        assert mine["notification"]["kind"] == "payment_sent"  # Alice gets only her own
        assert "balance" not in str(pushed)  # pushes never carry balances
