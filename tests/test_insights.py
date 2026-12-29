"""Money insights: categories, budgets and their alerts, monthly figures, recurring
payments and unusual spending. Each user sees and changes only their own."""

import calendar
from datetime import timedelta

from sqlalchemy import select, update

from app.db import SessionLocal
from app.events.publisher import drain
from app.models import Account, Notification, Transaction, utcnow
from app.seed import seed
from tests.conftest import add_user, headers_for, pay


def _backdate(txn_id: int, days: int) -> None:
    with SessionLocal() as db:
        db.execute(
            update(Transaction)
            .where(Transaction.id == txn_id)
            .values(created_at=utcnow() - timedelta(days=days))
        )
        db.commit()


def _merchant(handle: str, category: str) -> None:
    with SessionLocal() as db:
        db.add(
            Account(
                owner=handle.title(),
                balance_cents=0,
                handle=handle,
                kind="MERCHANT",
                merchant_category=category,
            )
        )
        db.commit()


def test_month_spending_matches_the_dashboard_and_is_categorised(client, accounts):
    _merchant("cafe", "food_drink")
    pay(client, "bob", 1_500, "i1", description="Taxi home")
    pay(client, "cafe", 450, "i2")
    pay(client, "bob", 2_000, "i3", description="Lunch")
    pay(client, "bob", 700, "i4")
    data = client.get("/api/v1/insights").json()
    dashboard = client.get("/api/v1/wallet/summary").json()

    assert data["spent_cents"] == dashboard["month_spent_cents"] == 4_650
    by_category = {c["category"]: c["cents"] for c in data["categories"]}
    assert by_category == {"Food & drink": 2_450, "Transport": 1_500, "Friends & family": 700}
    assert [p["amount_cents"] for p in data["largest"]] == [2_000, 1_500, 700, 450]
    assert data["series"][-1]["spent_cents"] == 4_650


def test_users_file_payments_under_their_own_categories(client, accounts):
    alice, bob = accounts
    first = pay(client, "bob", 1_000, "c1").json()["id"]
    assert client.get(f"/api/v1/transactions/{first}/category").json()["category"] == (
        "Friends & family"
    )
    assert client.post("/api/v1/categories", json={"name": "Climbing"}).status_code == 201
    assert client.post("/api/v1/categories", json={"name": "climbing"}).status_code == 409
    unknown = client.put(f"/api/v1/transactions/{first}/category", json={"category": "Pets"})
    assert unknown.status_code == 422

    body = {"category": "Climbing", "apply_to_payee": True}
    assert client.put(f"/api/v1/transactions/{first}/category", json=body).status_code == 200
    later = pay(client, "bob", 500, "c2").json()["id"]
    assert client.get(f"/api/v1/transactions/{later}/category").json()["category"] == "Climbing"

    # Bob received both: his own view of them is unaffected, and he can't touch alice's.
    bob_h = headers_for(bob)
    assert (
        client.get(f"/api/v1/transactions/{first}/category", headers=bob_h).json()["category"]
        == "Income"
    )
    carol = headers_for(add_user("carol"))
    assert client.get(f"/api/v1/transactions/{first}/category", headers=carol).status_code == 404
    put = client.put(f"/api/v1/transactions/{first}/category", json=body, headers=carol)
    assert put.status_code == 404

    assert client.delete("/api/v1/categories/Climbing").status_code == 204
    assert client.get(f"/api/v1/transactions/{later}/category").json()["category"] == (
        "Friends & family"
    )
    assert client.delete("/api/v1/categories/Groceries").status_code == 404  # built in


def test_budgets_track_spending_and_alert_once_per_level(client, accounts):
    _merchant("cafe", "food_drink")
    assert client.put("/api/v1/budgets", json={"category": "Food & drink", "amount_cents": 1_000})
    pay(client, "cafe", 500, "b1")
    drain()
    pay(client, "cafe", 350, "b2")  # 85%
    drain()
    pay(client, "cafe", 50, "b3")  # still 90%: no second 80% alert
    drain()
    pay(client, "cafe", 200, "b4")  # 110%
    drain()

    budget = client.get("/api/v1/budgets").json()[0]
    assert (budget["spent_cents"], budget["used_percent"], budget["state"]) == (1_100, 110, "over")
    assert budget["remaining_cents"] == -100
    # Month-end forecast: a straight line in whole days, today counted as gone.
    today = utcnow().date()
    month_days = calendar.monthrange(today.year, today.month)[1]
    assert budget["projected_cents"] == round(1_100 * month_days / today.day)
    with SessionLocal() as db:
        alerts = db.scalars(
            select(Notification.title).where(Notification.kind == "budget_alert")
        ).all()
    assert sorted(alerts) == ["Budget almost used", "Budget used up"]

    assert client.put("/api/v1/budgets", json={"category": "Pets", "amount_cents": 1}).status_code
    other = headers_for(add_user("carol"))
    assert client.delete(f"/api/v1/budgets/{budget['id']}", headers=other).status_code == 404
    assert client.get("/api/v1/budgets", headers=other).json() == []
    assert client.delete(f"/api/v1/budgets/{budget['id']}").status_code == 204


def test_recurring_payments_and_unusual_spending_are_found(client, accounts):
    with SessionLocal() as db:
        seed(db)  # the demo reserve that top-ups come from
    for i in range(2):
        top_up = client.post(
            "/api/v1/wallet/top-up",
            json={"amount_cents": 50_000},
            headers={"Idempotency-Key": f"t{i}"},
        )
        assert top_up.status_code == 201
    _merchant("gym", "utilities")
    for i, days in enumerate((95, 65, 35, 5)):
        txn = pay(client, "gym", 2_999, f"g{i}", description="Gym").json()["id"]
        _backdate(txn, days)
    for i in range(4):  # usual small payments in earlier months
        _backdate(pay(client, "bob", 800, f"s{i}").json()["id"], 40 + i * 10)
    big = pay(client, "bob", 40_000, "big").json()

    data = client.get("/api/v1/insights").json()
    gym = [r for r in data["recurring"] if r["handle"] == "gym"]
    assert gym and gym[0]["cadence"] == "monthly" and gym[0]["typical_cents"] == 2_999
    unusual = {u["kind"]: u for u in data["unusual"]}
    assert unusual["payment"]["reference"] == big["reference"]
