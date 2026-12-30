"""Balance history, activity, the health score and savings goals."""

from datetime import timedelta

from sqlalchemy import update

from app.db import SessionLocal
from app.models import SavingsGoal, Transaction, utcnow
from tests.conftest import headers_for, pay


def _set(txn_id: int, **values) -> None:
    with SessionLocal() as db:
        db.execute(update(Transaction).where(Transaction.id == txn_id).values(**values))
        db.commit()


def _goal(client, name="Trip", cents=5_000, days=70):
    when = (utcnow().date() + timedelta(days=days)).isoformat()
    body = {"name": name, "target_cents": cents, "target_date": when}
    return client.post("/api/v1/goals", json=body)


def test_balance_history_walks_back_through_the_payments(client, accounts):
    first = pay(client, "bob", 1_000, "h1").json()["id"]
    pay(client, "bob", 500, "h2")
    _set(first, created_at=utcnow() - timedelta(days=5, hours=1))
    data = client.get("/api/v1/wallet/history?range=1m").json()
    balances = [p["balance_cents"] for p in data["points"]]
    assert len(balances) == 31
    assert balances[0] == 10_000  # before either payment
    assert balances[-1] == 8_500 == client.get("/api/v1/wallet").json()["balance_cents"]
    assert balances[-2] == 9_000
    assert (data["change_cents"], data["in_cents"], data["out_cents"]) == (-1_500, 0, 1_500)

    week = client.get("/api/v1/wallet/history?range=1w").json()
    assert (week["points"][0]["balance_cents"], len(week["points"])) == (10_000, 29)
    day = client.get("/api/v1/wallet/history?range=1d").json()
    assert day["points"][0]["balance_cents"] == 9_000
    assert client.get("/api/v1/wallet/history?range=2y").status_code == 422


def test_returned_payments_leave_no_dip_in_the_history(client, accounts):
    # .61 is the simulated bank's "never received"; here the instant bank settles it, so
    # the status is set by hand to a returned payment, with the balance put back.
    txn = pay(client, "bob", 1_000, "r1").json()["id"]
    _set(txn, status="REVERSED")
    points = client.get("/api/v1/wallet/history?range=1d").json()["points"]
    assert {p["balance_cents"] for p in points} == {9_000}


def test_the_recipient_sees_their_own_history_and_activity(client, accounts):
    pay(client, "bob", 1_000, "o1")
    bob = headers_for(accounts[1])
    data = client.get("/api/v1/wallet/history?range=1w", headers=bob).json()
    assert (data["points"][0]["balance_cents"], data["points"][-1]["balance_cents"]) == (0, 1_000)
    days = client.get("/api/v1/wallet/activity?weeks=2", headers=bob).json()
    assert days[-1] == {"date": utcnow().date().isoformat(), "count": 1, "cents": 1_000}
    assert sum(d["count"] for d in days) == 1


def test_health_score_is_the_weighted_mean_of_measured_parts(client, accounts):
    assert client.get("/api/v1/wallet/health").json() == {"score": None, "days": 90, "parts": []}
    pay(client, "bob", 1_000, "s1")
    data = client.get("/api/v1/wallet/health").json()
    # No income and no budgets, so only two parts can be measured.
    assert [p["key"] for p in data["parts"]] == ["reliability", "available"]
    assert data["score"] == 100

    client.put("/api/v1/budgets", json={"category": "*", "amount_cents": 500})
    data = client.get("/api/v1/wallet/health").json()
    scores = {p["key"]: p["score"] for p in data["parts"]}
    assert scores == {"budgets": 0, "reliability": 100, "available": 100}
    assert data["score"] == round((20 * 100 + 15 * 100) / 65)


def test_goals_measure_what_was_saved_and_never_count_it_twice(client, accounts):
    bob = headers_for(accounts[1])
    client.headers.update(bob)
    assert _goal(client, "Bike", 600, days=70).status_code == 201
    assert _goal(client, "Trip", 5_000, days=140).status_code == 201
    with SessionLocal() as db:
        db.execute(update(SavingsGoal).values(created_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    assert [g["saved_cents"] for g in client.get("/api/v1/goals").json()] == [0, 0]
    client.headers.update(headers_for(accounts[0]))
    pay(client, "bob", 1_000, "g1")
    client.headers.update(bob)
    bike, trip = client.get("/api/v1/goals").json()
    assert (bike["name"], bike["saved_cents"], bike["percent"]) == ("Bike", 600, 100)
    assert (trip["name"], trip["saved_cents"], trip["percent"]) == ("Trip", 400, 8)
    assert bike["weekly_cents"] == 0
    assert trip["weekly_cents"] == 230  # 4,600 left over 20 weeks
    # No money moved.
    assert client.get("/api/v1/wallet").json()["balance_cents"] == 1_000


def test_goals_are_private_and_validated(client, accounts):
    goal = _goal(client).json()[0]["id"]
    bob = headers_for(accounts[1])
    assert client.get("/api/v1/goals", headers=bob).json() == []
    assert client.delete(f"/api/v1/goals/{goal}", headers=bob).status_code == 404
    assert _goal(client, days=0).status_code == 422
    assert _goal(client, name="   ").status_code == 422
    assert _goal(client, cents=0).status_code == 422
    assert client.delete(f"/api/v1/goals/{goal}").status_code == 204
    for i in range(10):
        assert _goal(client, name=f"g{i}").status_code == 201
    assert _goal(client).status_code == 409


def test_wealth_endpoints_need_a_sign_in(anon, accounts):
    for path in ("wallet/history", "wallet/activity", "wallet/health", "goals"):
        assert anon.get(f"/api/v1/{path}").status_code == 401
