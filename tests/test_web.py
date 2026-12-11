from app.db import SessionLocal
from app.seed import MERCHANT, SAMPLE_ACCOUNTS, seed
from tests.conftest import send


def test_web_app_endpoints(client, accounts):
    alice, bob = accounts
    send(client, alice, bob, 100, "w1")

    assert [a["owner"] for a in client.get("/accounts").json()] == ["alice", "bob"]
    assert [t["idempotency_key"] for t in client.get(f"/accounts/{bob}/transfers").json()] == ["w1"]
    assert client.get("/accounts/999999/transfers").json() == []
    assert "<title>PayStream</title>" in client.get("/").text
    assert "Pay with" in client.get("/checkout.html").text


def test_seed_adds_missing_accounts_once(client, accounts):
    with SessionLocal() as db:
        seed(db)
        seed(db)

    owners = [a["owner"] for a in client.get("/accounts").json()]
    # alice and bob came from the fixture; seed adds only the ones that are missing
    assert sorted(owners) == sorted(o for o, _ in SAMPLE_ACCOUNTS)
    assert MERCHANT in owners
