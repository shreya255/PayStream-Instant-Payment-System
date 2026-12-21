from sqlalchemy import select

from app.db import SessionLocal
from app.models import Account, AccountKind, Role
from app.seed import MERCHANT, MERCHANT_HANDLE, RESERVE, SAMPLE_ACCOUNTS, seed
from tests.conftest import add_user, headers_for, send


def test_web_app_endpoints(client, accounts):
    alice, bob = accounts
    send(client, alice, bob, 100, "w1")
    admin = headers_for(add_user("root", role=Role.ADMIN))

    owners = [a["owner"] for a in client.get("/accounts", headers=admin).json()]
    assert owners[:2] == ["alice", "bob"]
    assert [
        t["idempotency_key"] for t in client.get(f"/accounts/{bob}/transfers", headers=admin).json()
    ] == ["w1"]
    assert client.get("/accounts/999999/transfers", headers=admin).json() == []
    assert client.get("/").status_code == 200  # the web app, or a note to build it
    assert "Pay with" in client.get("/checkout.html").text
    assert client.get("/api/v1/nope").status_code == 404  # unknown API paths are not the web app


def test_security_headers(client):
    resp = client.get("/")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]
    assert client.get("/api/v1/me").headers["Cache-Control"] == "no-store"


def test_seed_adds_missing_accounts_once(client, accounts):
    with SessionLocal() as db:
        seed(db)
        seed(db)
        owners = list(db.scalars(select(Account.owner)))
        merchant = db.scalar(select(Account).where(Account.owner == MERCHANT))
        reserve = db.scalar(select(Account).where(Account.owner == RESERVE))

    # alice and bob came from the fixture; seed adds only the ones that are missing
    assert sorted(owners) == sorted([*(o for o, _ in SAMPLE_ACCOUNTS), RESERVE])
    assert (merchant.handle, merchant.kind) == (MERCHANT_HANDLE, AccountKind.MERCHANT)
    assert reserve.kind == AccountKind.SYSTEM
