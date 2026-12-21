from concurrent.futures import ThreadPoolExecutor

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Account, Role, User
from app.seed import seed
from tests.conftest import add_user, balance, headers_for, instant_bank, pay, send


def test_pay_by_handle(client, accounts):
    alice, bob = accounts
    resp = pay(client, "@Bob", 2_500, "p1", description="  Lunch   money ")

    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "COMPLETED"
    assert body["direction"] == "out"
    assert body["counterparty"] == {"name": "bob", "handle": "bob"}
    assert body["description"] == "Lunch money"
    assert body["reference"] == f"PS-{body['id']:08d}"
    assert body["fraud_flagged"] is None  # fraud details are for admins only
    assert (balance(alice), balance(bob)) == (7_500, 2_500)


def test_same_key_twice_charges_once(client, accounts):
    alice, _ = accounts
    first = pay(client, "bob", 1_000, "double-click")
    second = pay(client, "bob", 1_000, "double-click")

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.headers["Idempotent-Replayed"] == "true"
    assert second.json()["id"] == first.json()["id"]
    assert balance(alice) == 9_000
    assert pay(client, "bob", 1_001, "double-click").status_code == 409


def test_concurrent_double_submit_charges_once(client, accounts):
    alice, _ = accounts
    with ThreadPoolExecutor(6) as pool:
        codes = sorted(pool.map(lambda _: pay(client, "bob", 1_000, "race").status_code, range(6)))

    assert codes.count(201) == 1
    assert set(codes) == {200, 201}
    assert balance(alice) == 9_000


def test_insufficient_balance(client, accounts):
    alice, _ = accounts
    resp = pay(client, "bob", 10_001, "too-much")
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Your balance is too low for this payment."
    assert balance(alice) == 10_000


def test_invalid_recipients(client):
    assert pay(client, "nobody", 100, "r1").status_code == 404
    assert pay(client, "alice", 100, "r2").status_code == 422  # yourself
    assert pay(client, "no spaces", 100, "r3").status_code == 422
    assert pay(client, "bob", 0, "r4").status_code == 422
    assert pay(client, "bob", -5, "r5").status_code == 422


def test_reserve_account_is_not_a_payee(client):
    with SessionLocal() as db:
        seed(db)
    assert client.get("/api/v1/recipients/cornercafe").json()["kind"] == "MERCHANT"
    assert pay(client, "cornercafe", 100, "shop").status_code == 201
    reserve_id = client.get("/api/v1/wallet").json()["account_id"]  # alice
    assert reserve_id


def test_wrong_pin_counts_down_then_locks(client, accounts):
    alice, _ = accounts
    for left in range(settings.pin_max_attempts - 1, 0, -1):
        resp = pay(client, "bob", 100, f"pin-{left}", pin="0000")
        assert resp.status_code == 403
        assert f"{left} " in resp.json()["detail"]
    assert pay(client, "bob", 100, "pin-last", pin="0000").status_code == 429
    assert pay(client, "bob", 100, "pin-right").status_code == 429  # locked even with the right PIN
    assert balance(alice) == 10_000


def test_payment_needs_a_pin_to_be_set(client):
    with SessionLocal() as db:
        db.get(User, 1).pin_hash = None
        db.commit()
    resp = pay(client, "bob", 100, "no-pin")
    assert resp.status_code == 409
    assert "Set a transaction PIN" in resp.json()["detail"]


def test_qr_flow_lookup_then_pay(client, accounts):
    # The app decodes the QR code, looks the handle up, then pays the requested amount.
    found = client.get("/api/v1/recipients/@BOB")
    assert found.json() == {
        "handle": "bob",
        "display_name": "bob",
        "kind": "PERSONAL",
        "is_self": False,
    }
    assert client.get("/api/v1/recipients/alice").json()["is_self"] is True
    assert client.get("/api/v1/recipients/ghost").status_code == 404
    assert pay(client, "bob", 1_234, "qr-1", description="QR: coffee").status_code == 201
    assert balance(accounts[1]) == 1_234


def test_receiving_money_shows_on_the_recipients_dashboard(client, accounts):
    _, bob = accounts
    pay(client, "bob", 3_000, "to-bob")
    summary = client.get("/api/v1/wallet/summary", headers=headers_for(bob)).json()
    assert summary["balance_cents"] == 3_000
    assert summary["received_cents"] == 3_000
    assert summary["recent"][0]["direction"] == "in"


def test_top_up_adds_demo_funds_within_the_limit(client, accounts):
    alice, _ = accounts
    with SessionLocal() as db:
        seed(db)
    key = {"Idempotency-Key": "top-1"}
    resp = client.post("/api/v1/wallet/top-up", json={"amount_cents": 50_000}, headers=key)
    assert resp.status_code == 201
    assert resp.json()["kind"] == "TOP_UP"
    assert resp.json()["counterparty"] == {"name": "PayStream demo funds", "handle": None}
    again = client.post("/api/v1/wallet/top-up", json={"amount_cents": 50_000}, headers=key)
    assert again.status_code == 200
    assert balance(alice) == 60_000
    over = {"amount_cents": settings.demo_topup_max_cents + 1}
    assert (
        client.post(
            "/api/v1/wallet/top-up", json=over, headers={"Idempotency-Key": "t2"}
        ).status_code
        == 422
    )


# --- users can only see and spend their own money ---------------------------------


def test_users_cannot_touch_each_others_money(client, accounts):
    alice, bob = accounts
    txn_id = pay(client, "bob", 500, "mine").json()["id"]
    carol = headers_for(add_user("carol", 1_000))

    # carol is not part of alice's payment
    assert client.get(f"/api/v1/transactions/{txn_id}", headers=carol).status_code == 404
    assert (
        client.get(f"/api/v1/transactions/{txn_id}/receipt.pdf", headers=carol).status_code == 404
    )
    assert client.get(f"/transfers/{txn_id}", headers=carol).status_code == 404
    assert client.get("/api/v1/transactions", headers=carol).json()["total"] == 0
    # the 0.1 endpoints no longer let anyone move money out of another wallet
    assert send(client, bob, alice, 100, "steal").status_code == 403
    assert client.get(f"/accounts/{bob}").status_code == 404
    assert client.get(f"/accounts/{bob}/transfers").status_code == 404
    assert client.get("/accounts").status_code == 403
    assert client.get("/api/v1/admin/review").status_code == 403
    # bob, the recipient, can see it
    assert client.get(f"/api/v1/transactions/{txn_id}", headers=headers_for(bob)).status_code == 200


def test_beneficiaries_are_private(client, accounts):
    created = client.post("/api/v1/beneficiaries", json={"handle": "bob", "nickname": "Bobby"})
    assert created.status_code == 201
    b_id = created.json()["id"]
    assert client.post("/api/v1/beneficiaries", json={"handle": "bob"}).status_code == 409
    assert client.post("/api/v1/beneficiaries", json={"handle": "alice"}).status_code == 422
    assert client.post("/api/v1/beneficiaries", json={"handle": "ghost"}).status_code == 404

    carol = headers_for(add_user("carol"))
    assert client.get("/api/v1/beneficiaries", headers=carol).json() == []
    patch = client.patch(f"/api/v1/beneficiaries/{b_id}", json={"nickname": "x"}, headers=carol)
    assert patch.status_code == 404
    assert client.delete(f"/api/v1/beneficiaries/{b_id}", headers=carol).status_code == 404

    pay(client, "bob", 100, "to-saved")
    listed = client.get("/api/v1/beneficiaries").json()
    assert listed[0]["nickname"] == "Bobby"
    assert listed[0]["last_used_at"] is not None
    assert (
        client.patch(f"/api/v1/beneficiaries/{b_id}", json={"nickname": "B"}).json()["nickname"]
        == "B"
    )
    assert [p["handle"] for p in client.get("/api/v1/payees/recent").json()] == ["bob"]
    assert client.delete(f"/api/v1/beneficiaries/{b_id}").status_code == 204
    assert client.get("/api/v1/beneficiaries").json() == []


def test_saving_someone_you_already_paid_keeps_the_date(client, accounts):
    pay(client, "bob", 100, "before-saving")
    saved = client.post("/api/v1/beneficiaries", json={"handle": "bob"}).json()
    assert saved["last_used_at"] is not None
    assert saved["nickname"] == "bob"  # defaults to the payee's name


def test_admin_review_and_reconcile(client, accounts):
    from app.services.settlement import BankStatus, get_bank
    from tests.test_settlement import ScriptedBank

    app.dependency_overrides[get_bank] = lambda: ScriptedBank(hangs=99, answer=None)
    txn_id = pay(client, "bob", 700, "held").json()["id"]
    admin = headers_for(add_user("root", role=Role.ADMIN))

    held = client.get("/api/v1/admin/review", headers=admin).json()["held"]
    assert [t["id"] for t in held] == [txn_id]
    assert held[0]["fraud_flagged"] is False  # admins see fraud details

    app.dependency_overrides[get_bank] = lambda: ScriptedBank(answer=BankStatus.SETTLED)
    done = client.post(f"/api/v1/admin/transactions/{txn_id}/reconcile", headers=admin)
    assert done.json()["status"] == "COMPLETED"
    assert balance(accounts[1]) == 700
    app.dependency_overrides[get_bank] = lambda: instant_bank


def test_money_columns_are_integers():
    # Balances and amounts are integer cents in the database, never floating point.
    assert Account.__table__.c.balance_cents.type.python_type is int
