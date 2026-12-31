"""Merchants: keys, intents, checkout, links, refunds, settlements and isolation."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import (
    Account,
    ApiKey,
    CheckoutSession,
    Merchant,
    PaymentIntent,
    Status,
    Transaction,
    utcnow,
)
from app.services import ledger, settlement
from app.services.bank import SimulatedBank
from app.services.settlement import BankStatus, get_bank
from tests.conftest import PIN, add_user, balance, headers_for

SHOP = {"name": "Bean There", "handle": "beanthere", "category": "food_drink"}


@pytest.fixture
def shop(anon):
    """A business owned by olga, with one test key."""
    owner = add_user("olga")
    head = headers_for(owner)
    made = anon.post("/api/v1/merchant", json=SHOP, headers=head)
    assert made.status_code == 201, made.text
    key = anon.post("/api/v1/merchant/keys", json={"name": "server"}, headers=head).json()
    with SessionLocal() as db:
        merchant = db.scalar(select(Merchant))
        wallet = merchant.account_id
    return {
        "owner": owner,
        "head": head,
        "key": key,
        "api": {"Authorization": f"Bearer {key['secret']}"},
        "wallet": wallet,
    }


def new_session(anon, shop, cents=1_250, key="order-1", **extra):
    resp = anon.post(
        "/api/v1/gateway/checkout_sessions",
        json={"amount_cents": cents, "order_ref": "A-1", "description": "Two coffees", **extra},
        headers={**shop["api"], "Idempotency-Key": key},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def pay_session(anon, session_id, payer, pin=PIN):
    return anon.post(
        f"/api/v1/checkout/{session_id}/pay", json={"pin": pin}, headers=headers_for(payer)
    )


def intent(anon, shop, intent_id):
    return anon.get(f"/api/v1/gateway/payment_intents/{intent_id}", headers=shop["api"]).json()


def ledger_ok():
    with SessionLocal() as db:
        return ledger.verify(db).balanced


def test_a_customer_pays_a_checkout(anon, accounts, shop):
    alice, _ = accounts
    session = new_session(anon, shop, success_url="https://shop.example.com/thanks")
    assert session["url"].endswith(f"/checkout/{session['id']}")
    assert session["status"] == "open" and session["livemode"] is False

    seen = anon.get(f"/api/v1/checkout/{session['id']}").json()  # no sign-in needed to look
    assert (seen["merchant_name"], seen["amount_cents"]) == ("Bean There", 1_250)
    assert seen["success_url"] is None  # nothing to celebrate yet

    paid = pay_session(anon, session["id"], alice)
    assert paid.status_code == 201 and paid.json()["status"] == "COMPLETED"
    assert (balance(alice), balance(shop["wallet"]), balance(shop["owner"])) == (8_750, 1_250, 0)
    after = intent(anon, shop, session["payment_intent"])
    assert after["status"] == "succeeded" and after["reference"] == paid.json()["reference"]
    seen = anon.get(f"/api/v1/checkout/{session['id']}").json()
    assert seen["status"] == "succeeded"
    assert seen["success_url"] == "https://shop.example.com/thanks"
    assert ledger_ok()


def test_paying_twice_at_once_charges_once(anon, accounts, shop):
    alice, _ = accounts
    session = new_session(anon, shop)
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: pay_session(anon, session["id"], alice), range(6)))
    assert sorted(r.status_code for r in codes) == [200] * 5 + [201]
    assert len({r.json()["id"] for r in codes}) == 1
    assert balance(alice) == 8_750


def test_two_customers_cannot_both_pay_one_checkout(anon, accounts, shop):
    alice, _ = accounts
    carol = add_user("carol", 10_000)
    session = new_session(anon, shop)
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda who: pay_session(anon, session["id"], who), [alice, carol]))
    assert sorted(r.status_code for r in codes) == [201, 409]
    assert balance(alice) + balance(carol) == 20_000 - 1_250
    assert balance(shop["wallet"]) == 1_250


def test_a_failed_payment_can_be_tried_again(anon, accounts, shop):
    alice, _ = accounts

    class Refuses:
        def send(self, *_):
            raise ConnectionError

        def status(self, _):
            return BankStatus.NOT_FOUND

    session = new_session(anon, shop)
    normal = app.dependency_overrides[get_bank]
    app.dependency_overrides[get_bank] = lambda: Refuses()
    assert pay_session(anon, session["id"], alice).json()["status"] == "REVERSED"
    app.dependency_overrides[get_bank] = normal
    failed = intent(anon, shop, session["payment_intent"])
    assert failed["status"] == "requires_payment" and failed["last_error"]
    assert balance(alice) == 10_000

    assert pay_session(anon, session["id"], alice).json()["status"] == "COMPLETED"
    again = intent(anon, shop, session["payment_intent"])
    assert (again["status"], again["attempts"], again["last_error"]) == ("succeeded", 2, None)
    assert balance(alice) == 8_750 and ledger_ok()


def test_an_uncertain_payment_stays_processing_until_reconciled(anon, accounts, shop, monkeypatch):
    alice, _ = accounts
    monkeypatch.setattr(settings, "bank_delay_seconds", 0)
    session = new_session(anon, shop, cents=1_263)  # .63: the bank settles late

    class Silent:
        def send(self, *_):
            raise TimeoutError

        def status(self, _):
            raise ConnectionError

    app.dependency_overrides[get_bank] = lambda: Silent()
    assert pay_session(anon, session["id"], alice).json()["status"] == "UNKNOWN"
    assert intent(anon, shop, session["payment_intent"])["status"] == "processing"
    # Pressing pay again shows the same payment instead of starting another.
    assert pay_session(anon, session["id"], alice).status_code == 200

    with SessionLocal() as db:
        txn = db.scalar(select(Transaction).where(Transaction.status == Status.UNKNOWN))
        txn_id, cents = txn.id, txn.amount_cents
        db.commit()  # the bank writes on its own connection
        SimulatedBank()._contact(txn_id, cents, book=True)
        settlement.reconcile(db, txn_id, SimulatedBank())
    assert intent(anon, shop, session["payment_intent"])["status"] == "succeeded"
    assert balance(shop["wallet"]) == 1_263 and ledger_ok()


def test_checkout_refusals(anon, accounts, shop):
    alice, bob = accounts
    session = new_session(anon, shop)
    assert anon.post(f"/api/v1/checkout/{session['id']}/pay", json={"pin": PIN}).status_code == 401
    assert pay_session(anon, session["id"], alice, pin="0000").status_code == 403
    assert pay_session(anon, session["id"], bob).status_code == 422  # no money
    assert pay_session(anon, session["id"], shop["owner"]).status_code == 422  # own shop
    assert pay_session(anon, "cs_test_nope", alice).status_code == 404
    with SessionLocal() as db:
        db.execute(update(CheckoutSession).values(expires_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    assert pay_session(anon, session["id"], alice).status_code == 409
    assert balance(alice) == 10_000


def test_return_addresses_must_be_web_pages(anon, shop):
    for bad in ("javascript:alert(1)", "data:text/html,x", "/thanks", "https://u:p@x.example.com"):
        resp = anon.post(
            "/api/v1/gateway/checkout_sessions",
            json={"amount_cents": 100, "success_url": bad},
            headers={**shop["api"], "Idempotency-Key": "bad-url"},
        )
        assert resp.status_code == 422, bad


def test_intents_are_idempotent_and_cancellable(anon, accounts, shop):
    head = {**shop["api"], "Idempotency-Key": "i-1"}
    url = "/api/v1/gateway/payment_intents"
    first = anon.post(url, json={"amount_cents": 500}, headers=head)
    second = anon.post(url, json={"amount_cents": 500}, headers=head)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert anon.post(url, json={"amount_cents": 501}, headers=head).status_code == 409

    pid = first.json()["id"]
    assert anon.post(f"{url}/{pid}/cancel", headers=shop["api"]).json()["status"] == "canceled"
    resp = anon.post(
        "/api/v1/gateway/checkout_sessions",
        json={"payment_intent": pid},
        headers={**shop["api"], "Idempotency-Key": "x"},
    )
    assert resp.status_code == 409


def test_payment_links(anon, accounts, shop):
    alice, _ = accounts
    link = anon.post(
        "/api/v1/merchant/links",
        json={"title": "Tasting class", "amount_cents": 3_000},
        headers=shop["head"],
    ).json()
    public = anon.get(f"/api/v1/payment-links/{link['id']}").json()
    assert public["available"] and public["amount_cents"] == 3_000

    start = f"/api/v1/payment-links/{link['id']}/checkout"
    head = {**headers_for(alice), "Idempotency-Key": "visit"}
    sid = anon.post(start, headers=head).json()["checkout_id"]
    assert pay_session(anon, sid, alice).status_code == 201
    listed = anon.get("/api/v1/merchant/links", headers=shop["head"]).json()
    assert listed[0]["paid_count"] == 1

    anon.patch(f"/api/v1/merchant/links/{link['id']}", json={"active": False}, headers=shop["head"])
    head["Idempotency-Key"] = "later"
    assert anon.post(start, headers=head).status_code == 409


def test_keys_are_hashed_rotated_and_revoked(anon, shop):
    secret = shop["key"]["secret"]
    assert secret.startswith("sk_test_")
    with SessionLocal() as db:
        row = db.scalar(select(ApiKey))
        assert secret not in (row.key_hash, row.name) and len(row.key_hash) == 64
    listed = anon.get("/api/v1/merchant/keys", headers=shop["head"])
    assert secret not in listed.text and listed.json()[0]["hint"].endswith(secret[-4:])

    def works(key):
        head = {"Authorization": f"Bearer {key}"}
        return anon.get("/api/v1/gateway/payment_intents", headers=head).status_code

    kid = shop["key"]["id"]
    new = anon.post(f"/api/v1/merchant/keys/{kid}/rotate", headers=shop["head"]).json()
    assert (works(secret), works(new["secret"])) == (200, 200)  # both, for a day
    with SessionLocal() as db:
        db.get(ApiKey, kid).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert (works(secret), works(new["secret"])) == (401, 200)
    anon.delete(f"/api/v1/merchant/keys/{new['id']}", headers=shop["head"])
    assert works(new["secret"]) == 401
    assert works("sk_test_guess") == 401
    # A sign-in token is not a merchant key, and a key is not a sign-in.
    assert anon.get("/api/v1/gateway/payment_intents", headers=shop["head"]).status_code == 401
    assert anon.get("/api/v1/me", headers=shop["api"]).status_code == 401


def test_refunds_from_the_dashboard_and_the_api(anon, accounts, shop):
    alice, bob = accounts
    first, second = new_session(anon, shop, key="a"), new_session(anon, shop, key="b")
    one = pay_session(anon, first["id"], alice).json()
    pay_session(anon, second["id"], alice)

    url = f"/api/v1/merchant/payments/{one['id']}/refund"
    assert anon.post(url, json={"pin": "0000"}, headers=shop["head"]).status_code == 403
    assert anon.post(url, json={"pin": PIN}, headers=headers_for(bob)).status_code == 404
    done = anon.post(url, json={"pin": PIN}, headers=shop["head"])
    assert done.status_code == 200 and done.json()["status"] == "REFUNDED"
    assert intent(anon, shop, first["payment_intent"])["status"] == "refunded"

    body = {"payment_intent": second["payment_intent"]}
    assert anon.post("/api/v1/gateway/refunds", json=body, headers=shop["api"]).status_code == 201
    assert anon.post("/api/v1/gateway/refunds", json=body, headers=shop["api"]).status_code == 409
    assert (balance(alice), balance(shop["wallet"])) == (10_000, 0)
    assert ledger_ok()


def test_settlement_and_figures(anon, accounts, shop):
    alice, _ = accounts
    pay_session(anon, new_session(anon, shop, cents=4_000, key="a")["id"], alice)
    refunded = pay_session(anon, new_session(anon, shop, cents=1_000, key="b")["id"], alice).json()
    anon.post(
        f"/api/v1/merchant/payments/{refunded['id']}/refund",
        json={"pin": PIN},
        headers=shop["head"],
    )
    new_session(anon, shop, cents=700, key="c")  # never paid

    head = {**shop["head"], "Idempotency-Key": "s1"}
    url = "/api/v1/merchant/settlements"
    assert anon.post(url, json={"amount_cents": 4_001, "pin": PIN}, headers=head).status_code == 422
    for expected in (201, 200):  # the repeat moves nothing
        done = anon.post(url, json={"amount_cents": 2_500, "pin": PIN}, headers=head)
        assert done.status_code == expected and done.json()["kind"] == "PAYOUT"
    assert (balance(shop["wallet"]), balance(shop["owner"])) == (1_500, 2_500)
    assert anon.get(url, headers=shop["head"]).json()["total"] == 1

    f = anon.get("/api/v1/merchant/figures", headers=shop["head"]).json()
    assert (f["gross_cents"], f["refunded_cents"], f["net_cents"]) == (5_000, 1_000, 4_000)
    assert (f["available_cents"], f["settled_cents"], f["sales"]) == (1_500, 2_500, 2)
    assert sum(d["cents"] for d in f["daily"]) == 4_000
    assert f["checkouts"]["requires_payment"] == 1
    assert ledger_ok()


def test_one_business_cannot_reach_another(anon, accounts, shop):
    alice, bob = accounts
    session = new_session(anon, shop)
    txn = pay_session(anon, session["id"], alice).json()
    other = headers_for(bob)
    assert anon.get("/api/v1/merchant", headers=other).status_code == 404  # none yet
    anon.post(
        "/api/v1/merchant",
        json={"name": "Rival", "handle": "rival", "category": "gaming"},
        headers=other,
    )
    key = anon.post("/api/v1/merchant/keys", json={"name": "k"}, headers=other).json()
    api = {"Authorization": f"Bearer {key['secret']}", "Idempotency-Key": "z"}
    pid = session["payment_intent"]
    assert anon.get(f"/api/v1/gateway/payment_intents/{pid}", headers=api).status_code == 404
    assert (
        anon.get(f"/api/v1/gateway/checkout_sessions/{session['id']}", headers=api).status_code
        == 404
    )
    refund = anon.post("/api/v1/gateway/refunds", json={"payment_intent": pid}, headers=api)
    assert refund.status_code == 404
    url = f"/api/v1/merchant/payments/{txn['id']}/refund"
    assert anon.post(url, json={"pin": PIN}, headers=other).status_code == 404
    kid = shop["key"]["id"]
    assert anon.delete(f"/api/v1/merchant/keys/{kid}", headers=other).status_code == 404
    assert anon.get("/api/v1/merchant/payments", headers=other).json()["total"] == 0
    # The owner's page shows the sale without the customer's fraud score.
    sale = anon.get("/api/v1/merchant/payments", headers=shop["head"]).json()["items"][0]
    assert sale["order_ref"] == "A-1" and sale["transaction"]["risk_score"] is None


def test_one_business_each_with_a_free_handle(anon, accounts, shop):
    again = {**SHOP, "handle": "second"}
    assert anon.post("/api/v1/merchant", json=again, headers=shop["head"]).status_code == 409
    other = headers_for(accounts[0])
    assert anon.post("/api/v1/merchant", json=SHOP, headers=other).status_code == 409
    person = {**again, "category": "person"}
    assert anon.post("/api/v1/merchant", json=person, headers=other).status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(Account.user_id).where(Account.handle == "beanthere")) is None


def test_failed_api_calls_are_listed_without_secrets(anon, shop):
    head = {**shop["api"], "Idempotency-Key": "e"}
    anon.post("/api/v1/gateway/payment_intents", json={"amount_cents": -1}, headers=head)
    anon.get("/api/v1/gateway/payment_intents/pi_test_missing", headers=shop["api"])
    rows = anon.get("/api/v1/merchant/api-errors", headers=shop["head"])
    assert [r["status"] for r in rows.json()] == [404, 422]
    assert all(r["request_id"] for r in rows.json())
    assert shop["key"]["secret"] not in rows.text


def test_intent_moves_with_its_payment_or_not_at_all(anon, accounts, shop, monkeypatch):
    """A crash while completing leaves both the money and the intent as they were."""
    alice, _ = accounts
    session = new_session(anon, shop)
    real = ledger.settle

    def crash(db, txn):
        real(db, txn)
        raise RuntimeError("power cut")

    monkeypatch.setattr(ledger, "settle", crash)
    with pytest.raises(RuntimeError):
        pay_session(anon, session["id"], alice)
    monkeypatch.undo()
    with SessionLocal() as db:
        row = db.scalar(select(PaymentIntent))
        assert row.status == "processing"
        assert db.get(Transaction, row.transaction_id).status == Status.PROCESSING
    assert balance(shop["wallet"]) == 0 and ledger_ok()
