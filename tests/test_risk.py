"""The fraud check's outcomes: scores and bands, the four actions, what payers, payees
and analysts can do with a held payment, holds running out, and the model fallback."""

from datetime import timedelta

import pytest

from app.config import settings
from app.db import SessionLocal
from app.ml import model as fraud_model
from app.models import Account, FraudReview, RiskAssessment, Role, Transaction, utcnow
from app.services import ledger, risk
from tests.conftest import PIN, add_user, balance, headers_for, instant_bank, pay


@pytest.fixture(autouse=True)
def screening(monkeypatch):
    """Rules only, with the amount rule at $50: a $60 payment scores 40 (medium)."""
    monkeypatch.setattr(settings, "fraud_screening_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_enabled", False)
    monkeypatch.setattr(settings, "fraud_amount_threshold_cents", 5_000)


def _action(monkeypatch, action: str) -> None:
    monkeypatch.setattr(settings, "fraud_action_medium", action)


def _ledger_ok() -> None:
    with SessionLocal() as db:
        report = ledger.verify(db)
        assert report.balanced, report


# --- scores, bands, actions -----------------------------------------------------------


def test_bands_and_actions_follow_the_configured_thresholds(monkeypatch):
    assert [risk.band_for(s) for s in (0, 30, 31, 60, 61, 80, 81, 100)] == [
        "low",
        "low",
        "medium",
        "medium",
        "high",
        "high",
        "critical",
        "critical",
    ]
    assert [risk.action_for(risk.band_for(s)) for s in (10, 40, 70, 90)] == [
        "approve",
        "verify",
        "hold",
        "review",
    ]
    monkeypatch.setattr(settings, "fraud_band_medium", 50)
    assert risk.band_for(45) == "low"


def test_score_combines_model_anomaly_and_rules():
    combine = fraud_model.combine
    assert combine(None, None, 0, 0, 0) == 0  # rules only, nothing hit
    assert combine(None, None, 80, 0, 0) == 80  # two rule hits
    assert combine(0.5, 0.5, 0, 0.9, 0.1) == 45  # anomaly below the 90th percentile adds 0
    assert combine(0.5, 1.0, 0, 0.9, 0.1) == 55
    assert combine(0.99, 1.0, 80, 0.9, 0.1) == 100  # never above 100


def test_low_risk_payments_settle_and_are_recorded(client, accounts):
    paid = pay(client, "bob", 1_000, "low").json()
    assert paid["status"] == "COMPLETED"
    with SessionLocal() as db:
        row = db.query(RiskAssessment).one()
        assert (row.score, row.band, row.action, row.mode) == (0, "low", "approve", "rules_only")


# --- verify: the payer confirms ---------------------------------------------------------


def test_payer_confirms_with_pin_and_the_payment_settles(client, accounts):
    alice, bob = accounts
    held = pay(client, "bob", 6_000, "v1").json()
    assert (held["status"], held["risk_action"], held["risk_band"]) == (
        "ON_HOLD",
        "verify",
        "medium",
    )
    assert held["risk_score"] is None  # the score is for staff only
    assert balance(alice) == 4_000 and balance(bob) == 0  # reserved, not sent

    wrong = client.post(f"/api/v1/transactions/{held['id']}/confirm", json={"pin": "0000"})
    assert wrong.status_code == 403
    done = client.post(f"/api/v1/transactions/{held['id']}/confirm", json={"pin": PIN})
    assert done.json()["status"] == "COMPLETED"
    assert balance(bob) == 6_000
    _ledger_ok()


def test_payer_cancels_and_gets_the_money_back(client, accounts):
    alice, _ = accounts
    held = pay(client, "bob", 6_000, "c1").json()
    cancelled = client.post(f"/api/v1/transactions/{held['id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED"
    assert balance(alice) == 10_000
    again = client.post(f"/api/v1/transactions/{held['id']}/cancel")
    assert again.status_code == 409
    _ledger_ok()


def test_payee_sees_a_pending_payment_and_nothing_of_the_check(client, accounts):
    alice, bob = accounts
    held = pay(client, "bob", 6_000, "p1").json()
    bob_h = headers_for(bob)

    seen = client.get(f"/api/v1/transactions/{held['id']}", headers=bob_h).json()
    assert seen["status"] == "PENDING"
    assert seen["risk_band"] is None and seen["risk_action"] is None
    steps = client.get(f"/api/v1/transactions/{held['id']}/timeline", headers=bob_h).json()
    assert "ON_HOLD" not in {s["status"] for s in steps}
    # The payee can't confirm or cancel someone else's payment.
    assert (
        client.post(
            f"/api/v1/transactions/{held['id']}/confirm", json={"pin": PIN}, headers=bob_h
        ).status_code
        == 404
    )
    assert (
        client.post(f"/api/v1/transactions/{held['id']}/cancel", headers=bob_h).status_code == 404
    )


def test_unconfirmed_payments_are_returned_when_time_is_up(client, accounts):
    alice, _ = accounts
    held = pay(client, "bob", 6_000, "e1").json()
    with SessionLocal() as db:
        assert risk.release_due(db, instant_bank)["returned"] == 0  # not yet
        later = utcnow() + timedelta(minutes=settings.fraud_verify_minutes + 1)
        assert risk.release_due(db, instant_bank, later)["returned"] == 1
        assert db.get(Transaction, held["id"]).status == "CANCELLED"
    assert balance(alice) == 10_000
    _ledger_ok()


# --- hold: settles unless someone objects ----------------------------------------------------


def test_held_payments_settle_when_the_hold_ends(client, accounts, monkeypatch):
    _, bob = accounts
    _action(monkeypatch, "hold")
    held = pay(client, "bob", 6_000, "h1").json()
    assert (held["status"], held["risk_action"]) == ("ON_HOLD", "hold")
    with SessionLocal() as db:
        later = utcnow() + timedelta(minutes=settings.fraud_hold_minutes + 1)
        assert risk.release_due(db, instant_bank, later)["sent"] == 1
        assert db.get(Transaction, held["id"]).status == "COMPLETED"
    assert balance(bob) == 6_000
    _ledger_ok()


# --- review: an analyst decides ------------------------------------------------------------


def test_analyst_approves_or_rejects_a_payment_under_review(client, accounts, monkeypatch):
    alice, bob = accounts
    _action(monkeypatch, "review")
    analyst = headers_for(add_user("ana", role=Role.FRAUD_ANALYST))
    first = pay(client, "bob", 6_000, "r1").json()
    second = pay(client, "bob", 3_000, "r2", description="x").json()
    assert first["status"] == "ON_HOLD" and second["status"] == "COMPLETED"  # $30: no rule

    queue = client.get("/api/v1/fraud/alerts", headers=analyst).json()
    assert [a["transaction"]["id"] for a in queue] == [first["id"]]
    assert queue[0]["assessment"]["rule_hits"] == ["amount_threshold"]
    assert queue[0]["assessment"]["reasons"][0]["text"].startswith("Amount is at or above")

    # A payer can't confirm a payment waiting for an analyst.
    mine = client.post(f"/api/v1/transactions/{first['id']}/confirm", json={"pin": PIN})
    assert mine.status_code == 409

    url = f"/api/v1/fraud/transactions/{first['id']}/decision"
    rejected = client.post(
        url, json={"decision": "reject", "note": "not the owner"}, headers=analyst
    )
    assert rejected.json()["status"] == "CANCELLED"
    assert balance(alice) == 10_000 - 3_000
    assert client.post(url, json={"decision": "approve"}, headers=analyst).status_code == 409

    third = pay(client, "bob", 6_000, "r3").json()
    url = f"/api/v1/fraud/transactions/{third['id']}/decision"
    approved = client.post(url, json={"decision": "approve"}, headers=analyst)
    assert approved.json()["status"] == "COMPLETED"
    assert balance(bob) == 3_000 + 6_000

    detail = client.get(f"/api/v1/fraud/transactions/{first['id']}", headers=analyst).json()
    assert [r["decision"] for r in detail["reviews"]] == ["HELD", "REJECTED"]
    assert "not the owner" in detail["reviews"][1]["note"]
    assert detail["reviews"][1]["actor_name"] == "ana"
    with SessionLocal() as db:
        assert db.query(FraudReview).filter_by(decision="APPROVED").count() == 1
    _ledger_ok()


def test_only_analysts_and_admins_reach_fraud_monitoring(client, accounts):
    pay(client, "bob", 6_000, "a1")
    paths = [
        "/api/v1/fraud/overview",
        "/api/v1/fraud/alerts",
        "/api/v1/fraud/reviews",
        "/api/v1/fraud/model",
    ]
    for path in paths:
        assert client.get(path).status_code == 403  # alice
    for role in (Role.ADMIN, Role.FRAUD_ANALYST):
        staff = headers_for(add_user(f"staff-{role}", role=role))
        assert all(client.get(p, headers=staff).status_code == 200 for p in paths)


def test_overview_counts_come_from_the_assessments(client, accounts):
    analyst = headers_for(add_user("ana", role=Role.FRAUD_ANALYST))
    pay(client, "bob", 100, "o1")
    pay(client, "bob", 200, "o2")
    pay(client, "bob", 6_000, "o3")
    data = client.get("/api/v1/fraud/overview", headers=analyst).json()
    assert data["monitored"] == 3 and data["flagged"] == 1
    assert data["by_band"] == {"low": 2, "medium": 1, "high": 0, "critical": 0}
    assert data["held_now"] == {"verify": 1, "hold": 0, "review": 0}
    assert sum(b["count"] for b in data["score_histogram"]) == 3
    assert data["trend"][-1]["monitored"] == 3


# --- the model, and the rules when there is none ---------------------------------------------


def test_rules_alone_when_the_model_is_missing(client, accounts, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "fraud_model_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_dir", str(tmp_path / "nothing-here"))
    held = pay(client, "bob", 6_000, "m1").json()
    assert held["status"] == "ON_HOLD"
    with SessionLocal() as db:
        row = db.query(RiskAssessment).one()
        assert (row.mode, row.score, row.model_version) == ("rules_only", 40, None)
    analyst = headers_for(add_user("ana", role=Role.FRAUD_ANALYST))
    card = client.get("/api/v1/fraud/model", headers=analyst).json()
    assert card["loaded"] is False and card["mode"] == "rules_only"


def test_rules_alone_when_the_model_files_are_broken(client, accounts, monkeypatch, tmp_path):
    broken = tmp_path / "broken"
    (broken / "v1").mkdir(parents=True)
    (broken / "CURRENT").write_text("v1")
    (broken / "v1" / "metadata.json").write_text("{not json")
    monkeypatch.setattr(settings, "fraud_model_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_dir", str(broken))
    assert pay(client, "bob", 100, "m2").json()["status"] == "COMPLETED"
    with SessionLocal() as db:
        assert db.query(RiskAssessment).one().mode == "rules_only"


trained = pytest.mark.skipif(
    fraud_model.current_version(risk.PROJECT_ROOT / "ml/artifacts/fraud") is None,
    reason="no trained model: run python -m app.ml.train",
)


@trained
def test_trained_model_scores_a_live_payment(client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "fraud_model_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_dir", "ml/artifacts/fraud")
    paid = pay(client, "bob", 1_200, "m3", description="Lunch").json()
    with SessionLocal() as db:
        row = db.query(RiskAssessment).one()
        assert row.mode == "hybrid" and row.model_version
        assert 0 <= row.score <= 100 and 0 <= row.probability <= 1
        assert 0 <= row.anomaly_percentile <= 1
        assert row.band == risk.band_for(row.score)
        assert paid["status"] == ("COMPLETED" if row.action == "approve" else "ON_HOLD")
    analyst = headers_for(add_user("ana", role=Role.FRAUD_ANALYST))
    card = client.get("/api/v1/fraud/model", headers=analyst).json()
    assert card["loaded"] is True and card["synthetic_data"] is True
    assert card["metrics"]["test_rows"] > 0  # read from the model's metrics.json
    assert 0 < card["metrics"]["hybrid_score"]["roc_auc"] <= 1


@trained
def test_a_burst_of_gift_card_buys_from_a_new_device_scores_higher(client, accounts, monkeypatch):
    """Same payer, same amounts: a familiar coffee shop from a known device against a
    run of gift card buys from a device never seen. The model alone, no rules."""
    monkeypatch.setattr(settings, "fraud_model_enabled", True)
    monkeypatch.setattr(settings, "fraud_model_dir", "ml/artifacts/fraud")
    monkeypatch.setattr(settings, "fraud_amount_threshold_cents", 10**9)
    monkeypatch.setattr(settings, "fraud_velocity_max", 1_000)
    with SessionLocal() as db:
        for handle, category in (("cafe", "food_drink"), ("giftshop", "gift_cards")):
            db.add(
                Account(
                    owner=handle,
                    balance_cents=0,
                    handle=handle,
                    kind="MERCHANT",
                    merchant_category=category,
                )
            )
        db.commit()

    def pay_from(device: str, to: str, cents: int, key: str):
        body = {"to_handle": to, "amount_cents": cents, "pin": PIN}
        headers = {"Idempotency-Key": key, "X-Device-Id": device}
        return client.post("/api/v1/payments", json=body, headers=headers)

    for i in range(3):
        pay_from("alice-phone", "cafe", 450, f"cafe{i}")
    for i in range(4):
        pay_from(f"unknown-{i}", "giftshop", 2_000, f"gift{i}")
    with SessionLocal() as db:
        scores = [r.score for r in db.query(RiskAssessment).order_by(RiskAssessment.id)]
    assert max(scores[3:]) > max(scores[:3])
