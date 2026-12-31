"""Load test. Run it against a throwaway server and database, never your real one:

    .venv\\Scripts\\python perf\\run.py

perf/run.py starts that server, seeds people, runs this file and prints the results.
Three kinds of visitor: one browses the dashboard, one reads history, one pays.
"""

import json
import os
import random
import uuid
from itertools import cycle

from locust import HttpUser, between, task

with open(os.environ["PERF_USERS"], encoding="utf-8") as f:
    PEOPLE = json.load(f)
turn = cycle(PEOPLE)
HANDLES = [p["handle"] for p in PEOPLE]


class SignedIn(HttpUser):
    abstract = True
    wait_time = between(0.1, 0.5)

    def on_start(self):
        self.me = next(turn)
        self.client.headers["Authorization"] = f"Bearer {self.me['token']}"


class Dashboard(SignedIn):
    weight = 2

    @task(3)
    def wallet(self):
        self.client.get("/api/v1/wallet")

    @task(3)
    def summary(self):
        self.client.get("/api/v1/wallet/summary")

    @task(2)
    def balance_history(self):
        self.client.get("/api/v1/wallet/history?range=1m", name="/api/v1/wallet/history")

    @task(1)
    def insights(self):
        self.client.get("/api/v1/insights")


class History(SignedIn):
    weight = 2

    @task(3)
    def first_page(self):
        self.client.get("/api/v1/transactions?page_size=20", name="/api/v1/transactions")

    @task(1)
    def filtered(self):
        self.client.get(
            "/api/v1/transactions?status=COMPLETED&page=2", name="/api/v1/transactions (filtered)"
        )


class Payer(SignedIn):
    weight = 2

    @task
    def pay(self):
        to = random.choice([h for h in HANDLES if h != self.me["handle"]])
        body = {
            "to_handle": to,
            # Never ends in .61 to .64: those cents trigger the slow bank scenarios.
            "amount_cents": random.randint(1, 9) * 100 + 25,
            "pin": self.me["pin"],
        }
        head = {"Idempotency-Key": str(uuid.uuid4())}
        self.client.post("/api/v1/payments", json=body, headers=head)
