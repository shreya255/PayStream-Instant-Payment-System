"""The fraud rules, run before settlement. Rules only here (no model), so the scores are
known exactly: each rule hit adds FRAUD_RULE_POINTS (40), a medium risk."""

import pytest

from app.config import settings
from app.models import Role
from tests.conftest import add_user, headers_for, send


@pytest.fixture(autouse=True)
def rules_only(monkeypatch):
    monkeypatch.setattr(settings, "fraud_screening_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_enabled", False)


def test_large_amount_is_held_for_the_payer_to_confirm(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "fraud_amount_threshold_cents", 5_000)
    alice, bob = accounts

    txn_id = send(client, alice, bob, 6_000, "big").json()["id"]

    txn = client.get(f"/transfers/{txn_id}").json()
    assert txn["status"] == "ON_HOLD"  # checked before the bank sees it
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
    assert flagged[0]["status"] == "ON_HOLD"


def test_normal_transfer_not_flagged(client, accounts):
    alice, bob = accounts
    txn_id = send(client, alice, bob, 100, "ok").json()["id"]

    txn = client.get(f"/transfers/{txn_id}").json()
    assert (txn["status"], txn["fraud_flagged"]) == ("COMPLETED", False)
    admin = headers_for(add_user("root", role=Role.ADMIN))
    assert client.get("/fraud/flagged", headers=admin).json() == []
    assert client.get("/fraud/flagged").status_code == 403  # alice is not an admin
