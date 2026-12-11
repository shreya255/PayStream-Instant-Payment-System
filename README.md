# PayStream

PayStream is an instant payment API built with FastAPI, SQLAlchemy 2 and Oracle Database. Transfers are
idempotent, row-locked against overdrafts, retried and reversed when the bank times out, and checked for
fraud in the background. It also serves a demo wallet and a "Pay with PayStream" shop checkout.

## Prerequisites & Installation

All commands are PowerShell and run from the repository root.

**Option 1: Docker with Oracle.** Requires Docker Desktop.

```powershell
docker compose up --build
```

This starts Oracle Database Free (`gvenzl/oracle-free:23-slim-faststart`) and the API. On the first start,
Oracle needs a minute or two before the API comes up. The app is ready when the log shows
`Application startup complete`. Press Ctrl+C to stop it.

`docker compose down` removes the containers, and the Oracle data with them. The next `up` starts again
from the sample accounts.

**Option 2: Local with SQLite.** Requires Python 3.11 or later. No Docker needed. `py -0` lists the
installed versions. Replace `3.13` below with any of them that is 3.11 or later, since a bare `py` may
start an older one.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\uvicorn app.main:app --reload
```

The database is the file `paystream.db` in the repository root. Delete it to start again from the sample
accounts.

Both options serve the app at http://localhost:8000. On startup the app creates its tables and adds any
missing sample accounts:

| id | Owner | Starting balance |
|----|-------|------------------|
| 1 | alice | $50,000.00 |
| 2 | bob | $5,000.00 |
| 3 | carol | $2,500.00 |
| 4 | dave | $0.00 |
| 5 | Corner Café | $0.00 (the demo shop) |

## Configuration

Settings come from environment variables, read once at startup in `app/config.py`. All are optional.

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./paystream.db` | SQLAlchemy URL. `docker-compose.yml` sets it to `oracle+oracledb://paystream:paystream@oracle:1521/?service_name=FREEPDB1`. |
| `SETTLEMENT_TIMEOUT_SECONDS` | `2` | Timeout for each bank call |
| `SETTLEMENT_MAX_ATTEMPTS` | `3` | Bank calls before a transfer is reversed |
| `SETTLEMENT_BACKOFF_SECONDS` | `0.5` | Waits `backoff × attempt` seconds between attempts |
| `BANK_TIMEOUT_RATE` | `0.1` | Share of simulated bank calls that time out (`0` to `1`) |
| `FRAUD_AMOUNT_THRESHOLD_CENTS` | `1000000` | Flags transfers of at least this amount ($10,000) |
| `FRAUD_VELOCITY_MAX` | `5` | Flags a sender with more transfers than this in the window |
| `FRAUD_VELOCITY_WINDOW_SECONDS` | `60` | Length of the velocity window |
| `TEST_DATABASE_URL` | unset | Tests only: runs the suite against this database instead of a temporary SQLite file |

To set one for a local run, assign it in the same PowerShell session before starting the server:

```powershell
$env:BANK_TIMEOUT_RATE = "1"
.venv\Scripts\uvicorn app.main:app --reload
```

For Docker, add the variable under `services.api.environment` in `docker-compose.yml`.

## Usage

**In the browser**

| URL | What it is |
|-----|------------|
| http://localhost:8000/ | Wallet: balances, sending money, activity, and the Risk review tab of flagged transfers |
| http://localhost:8000/checkout.html | Demo shop that takes payment through a PayStream sheet |
| http://localhost:8000/docs | Interactive API documentation |

**Over HTTP.** All amounts are integer cents. Run these in a second PowerShell window while the app is
running.

Send $25.00 from alice to bob. Every transfer needs an `Idempotency-Key` header of 1 to 64 characters:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/transfers -Headers @{"Idempotency-Key"="demo-1"} -ContentType "application/json" -Body '{"from_account_id":1,"to_account_id":2,"amount_cents":2500}'
```

Repeat the same request with the same key and nothing is charged again. The API returns the original
transaction with status `200` and the header `Idempotent-Replayed: true`:

```powershell
(Invoke-WebRequest -UseBasicParsing -Method Post -Uri http://localhost:8000/transfers -Headers @{"Idempotency-Key"="demo-1"} -ContentType "application/json" -Body '{"from_account_id":1,"to_account_id":2,"amount_cents":2500}').Headers["Idempotent-Replayed"]
```

Read data:

```powershell
Invoke-RestMethod http://localhost:8000/accounts
Invoke-RestMethod http://localhost:8000/accounts/1
Invoke-RestMethod http://localhost:8000/accounts/1/transfers
Invoke-RestMethod http://localhost:8000/transfers/1
Invoke-RestMethod http://localhost:8000/fraud/flagged
```

| Endpoint | Returns |
|----------|---------|
| `POST /transfers` | `201` with the new transaction. Its `status` is `COMPLETED`, or `REVERSED` when the bank never confirmed and the sender was refunded. |
| `GET /transfers/{id}` | One transaction |
| `GET /accounts` | All accounts |
| `GET /accounts/{id}` | One account |
| `GET /accounts/{id}/transfers` | The account's 50 newest transfers, sent or received |
| `GET /fraud/flagged` | Transfers flagged by the fraud check, with `fraud_reasons` (`amount_threshold`, `high_velocity`) |

`POST /transfers` errors:

| Status | Cause |
|--------|-------|
| `404` | An account doesn't exist |
| `409` | The `Idempotency-Key` was already used with a different body |
| `422` | Missing `Idempotency-Key`, insufficient funds, amount not above 0, or the same account on both sides |

## Project Structure

```
app/
  main.py               FastAPI app: creates tables, seeds accounts, serves app/static at /
  config.py             Settings from environment variables
  db.py                 Engine and sessions (SQLite takes a database lock in place of row locks)
  seed.py               Sample accounts
  api/routes.py         HTTP endpoints
  models/__init__.py    Account and Transaction tables, Status enum
  schemas/__init__.py   Request and response models
  services/
    transfers.py        Idempotency check, sender row lock (SELECT ... FOR UPDATE), funds reservation
    settlement.py       Bank call with timeout and retries, PENDING -> COMPLETED / FAILED -> REVERSED
    fraud.py            Background fraud rules
  static/
    index.html          Wallet web app
    checkout.html       "Pay with PayStream" shop demo
tests/                  pytest suite
docker-compose.yml      Oracle Free and the API
Dockerfile              API image
.gitlab-ci.yml          CI: ruff lint, tests on SQLite, tests on Oracle
```

## Running Tests

Tests and lint, as CI runs them. Run the setup commands from Option 2 first. The tests use a fresh SQLite
file for each test, so the app doesn't need to be running.

```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
```

Against Oracle, which is the only run that exercises real `SELECT ... FOR UPDATE` row locks:

```powershell
docker compose up -d oracle
$env:TEST_DATABASE_URL = "oracle+oracledb://paystream:paystream@localhost:1521/?service_name=FREEPDB1"
.venv\Scripts\python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
```

The Oracle run drops and recreates the tables, which wipes the Docker app's data. To return to the sample
accounts afterwards:

```powershell
docker compose down
docker compose up -d
```
