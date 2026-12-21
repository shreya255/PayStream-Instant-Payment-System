from app.config import settings
from app.models import Role
from tests.conftest import add_user, headers_for, send


def test_large_amount_is_flagged(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "fraud_amount_threshold_cents", 5_000)
    alice, bob = accounts

    txn_id = send(client, alice, bob, 6_000, "big").json()["id"]

    # TestClient runs background tasks before returning, so the flag is visible now
    txn = client.get(f"/transfers/{txn_id}").json()
    assert txn["status"] == "COMPLETED"  # flagging does not block the payment
    assert txn["fraud_flagged"] is True
    assert txn["fraud_reasons"] == "amount_threshold"


def test_high_velocity_is_flagged(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "fraud_velocity_max", 3)
    alice, bob = accounts

    ids = [send(client, alice, bob, 100, f"v{i}").json()["id"] for i in range(4)]

    admin = headers_for(add_user("root", role=Role.ADMIN))
    flagged = client.get("/fraud/flagged", headers=admin).json()
    assert [t["id"] for t in flagged] == ids[3:]
    assert flagged[0]["fraud_reasons"] == "high_velocity"


def test_normal_transfer_not_flagged(client, accounts):
    alice, bob = accounts
    txn_id = send(client, alice, bob, 100, "ok").json()["id"]

    assert client.get(f"/transfers/{txn_id}").json()["fraud_flagged"] is False
    admin = headers_for(add_user("root", role=Role.ADMIN))
    assert client.get("/fraud/flagged", headers=admin).json() == []
    assert client.get("/fraud/flagged").status_code == 403  # alice is not an admin
