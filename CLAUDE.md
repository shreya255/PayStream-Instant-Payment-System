# PayStream

PayStream is an instant payment API built on FastAPI and SQLAlchemy 2. It runs on Oracle Database, and
development and tests fall back to SQLite.
Money is always integer cents in `*_cents` columns, never floats.

## Layout

| Path | Role |
|------|------|
| `app/main.py` | FastAPI app. On startup it creates the tables and seeds sample accounts. Serves `app/static/` at `/`, mounted after the API routes. |
| `app/static/index.html` | The wallet at `/`: one self-contained page (plain JS, no build step) with a wallet view and a risk review view |
| `app/static/checkout.html` | "Pay with PayStream" demo: a shop checkout that pays the `Corner Café` account through a PayStream sheet. The order number is the `Idempotency-Key`, with an attempt suffix after a reversal. |
| `app/api/routes.py` | HTTP layer for `POST /transfers`, `GET /transfers/{id}`, `GET /accounts`, `GET /accounts/{id}`, `GET /accounts/{id}/transfers` (newest 50) and `GET /fraud/flagged` |
| `app/models/` | ORM models `Account` and `Transaction`, and the `Status` enum |
| `app/schemas/` | Pydantic request and response models |
| `app/services/transfers.py` | `submit` entry point: idempotency check, sender row lock and funds reservation, then settlement |
| `app/services/settlement.py` | Bank call with timeout and retries, the state machine, and reversal |
| `app/services/fraud.py` | Rule-based fraud check that runs as a FastAPI `BackgroundTask` |
| `app/db.py` | Engine and session factory. On SQLite, `BEGIN IMMEDIATE` stands in for row locks. |
| `app/seed.py` | Sample accounts alice, bob, carol, dave and the shop `Corner Café`. On each startup it adds any that are missing, by owner name. |

## Transfer flow for `POST /transfers`

1. Every request needs an `Idempotency-Key` header of 1 to 64 characters. If a transaction with that key
   exists, the API returns it with status `200` and the header `Idempotent-Replayed: true`, and debits
   nothing. Reusing a key with a different body returns `409`. Two concurrent requests with the same key
   race on the unique constraint on `transactions.idempotency_key`. The loser rolls back its debit and
   returns the winner's row.
2. The API runs `SELECT ... FOR UPDATE` on the sender row and checks the balance. It then debits the sender
   and inserts a `PENDING` transaction in the same database transaction. Insufficient funds returns `422`
   and records nothing, so a retry with the same key can succeed later. A `CHECK (balance_cents >= 0)`
   constraint backs up the balance check.
3. The API calls the bank in a thread pool, and each call times out after `SETTLEMENT_TIMEOUT_SECONDS`. It
   holds no database transaction during the call. It retries timeouts up to `SETTLEMENT_MAX_ATTEMPTS` times
   with linear backoff.
4. After the API sends the response, a background task checks the transaction for fraud and flags it. The
   task never blocks or reverses a payment. Flagged transactions appear in `GET /fraud/flagged` for review.

## State machine in `app/services/settlement.py`

`TRANSITIONS` allows these paths:

```
PENDING --bank ok--> COMPLETED                (receiver row locked and credited)
PENDING --retries exhausted--> FAILED --> REVERSED   (sender row locked and refunded)
```

Any other transition raises `ValueError`. Settlement commits `FAILED` first, then refunds the sender and
commits `REVERSED`.

Known gaps:
- A process crash during settlement leaves the transaction `PENDING` or `FAILED` with the funds still
  reserved. No recovery sweep exists yet.
- A bank call that timed out may still have settled. A real integration must query the bank before it
  reverses a transaction.

## Fraud rules in `app/services/fraud.py`

- `amount_threshold` flags an amount of at least `FRAUD_AMOUNT_THRESHOLD_CENTS`.
- `high_velocity` flags a sender with more than `FRAUD_VELOCITY_MAX` transfers in the last
  `FRAUD_VELOCITY_WINDOW_SECONDS`, counting this one.

## Environment variables

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./paystream.db` | For Oracle, for example `oracle+oracledb://paystream:paystream@localhost:1521/?service_name=FREEPDB1` |
| `SETTLEMENT_TIMEOUT_SECONDS` | `2` | Timeout for each bank call |
| `SETTLEMENT_MAX_ATTEMPTS` | `3` | Bank calls before the transaction goes to `FAILED` and then `REVERSED` |
| `SETTLEMENT_BACKOFF_SECONDS` | `0.5` | Sleep of `backoff * attempt` seconds between attempts |
| `BANK_TIMEOUT_RATE` | `0.1` | Share of simulated bank calls that hang past the timeout |
| `FRAUD_AMOUNT_THRESHOLD_CENTS` | `1000000` | $10,000 |
| `FRAUD_VELOCITY_MAX` | `5` | Transfers allowed in the velocity window |
| `FRAUD_VELOCITY_WINDOW_SECONDS` | `60` | Length of the velocity window |
| `TEST_DATABASE_URL` | unset | Tests only. Runs the suite against Oracle instead of SQLite and drops the tables. |

## Commands

```bash
# Oracle and the API in Docker. Oracle takes a minute or two on its first start.
docker compose up --build            # web app at http://localhost:8000, API docs at /docs

# Local run on SQLite
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt   # use bin/ on Linux and macOS
uvicorn app.main:app --reload

# Lint and tests, the same commands CI runs
ruff check . && ruff format --check .
pytest -q

# Tests against the Oracle container. This drops and recreates the tables.
docker compose up -d oracle
TEST_DATABASE_URL="oracle+oracledb://paystream:paystream@localhost:1521/?service_name=FREEPDB1" pytest -q
```

Example transfer:

```bash
curl -X POST localhost:8000/transfers -H "Idempotency-Key: abc123" -H "Content-Type: application/json" \
  -d '{"from_account_id": 1, "to_account_id": 2, "amount_cents": 2500}'
```

## Testing notes

- SQLite has no row locks, so the app takes the database write lock at `BEGIN` instead. The concurrency
  tests check that balances stay consistent. Only a run against Oracle tests a real `FOR UPDATE`.
- CI runs the suite twice. The `test` job uses SQLite. The `test:oracle` job uses a `gvenzl/oracle-free`
  service container, needs a runner with the Docker executor, and polls for up to 5 minutes until Oracle
  accepts connections.
- `TestClient` runs background tasks before it returns, so a test can assert fraud flags right after a
  request.
- Tests replace the bank through `app.dependency_overrides[get_bank]` and shorten timeouts by patching
  `app.config.settings` with `monkeypatch`.
