# PayStream AI

PayStream AI is a simulated instant payment platform: a FastAPI and SQLAlchemy 2 backend (Oracle Database
in production, SQLite locally) with a React web app. People sign up, get a wallet and a handle, and pay
each other by handle or QR code. Payments are idempotent, row-locked against overdrafts, retried when the
bank is slow, and never refunded on a guess when the bank's answer is lost. A fraud check runs in the
background.

**No real money moves.** Balances are simulated, the bank is simulated, and the app never asks for card
or bank details. The "AI" features are planned for later; see [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## What you can do

| In the web app | How |
|----------------|-----|
| Create an account, sign in, sign out | Email and password. Sessions renew quietly for 7 days. |
| See your wallet | Balance, money in and out, spending this month, two charts and recent activity |
| Send money | By handle, saved beneficiary or recent payee. Review, then confirm with your transaction PIN. |
| Receive money | Your handle and QR code, with an optional amount and note. Copy, download or share. |
| Scan and pay | Scan a PayStream QR code with the camera, or upload a photo of one |
| Add demo funds | Up to $1,000.00 at a time, from a simulated reserve |
| Transaction history | Search, filter by date, amount, status and type, sort, page, export CSV, open details, download a PDF receipt |
| Beneficiaries | Save, rename and remove payees; recently paid people are suggested |
| Settings | Name, password, PIN, theme (light, dark or match device), notification choices |
| Admin review | Admins see payments waiting on the bank and payments the fraud rules flagged, and can ask the bank about a held payment |

There is also a demo shop at `/checkout.html` that hands its payment over to PayStream.

## How a payment works

A payment happens in two steps. **Reserve:** take the money from the sender and record the transfer as
`PENDING`. **Settle:** ask the bank to move it, then deliver it to the receiver, or give it back to the
sender only once the bank confirms it never got the payment.

```mermaid
flowchart TD
    A["POST /api/v1/payments<br/>Idempotency-Key header, PIN in the body"] --> P{"PIN correct?"}
    P -- no --> R0["403, or 429 after 5 wrong tries"]
    P -- yes --> B{"Key seen before?"}
    B -- "yes, same request" --> R1["200: the original payment<br/>Idempotent-Replayed: true<br/>nothing charged again"]
    B -- "yes, different request" --> R2["409 Conflict"]
    B -- no --> C["Lock the sender's row<br/>SELECT ... FOR UPDATE"]
    C --> E{"Enough money?"}
    E -- no --> R4["422, nothing saved"]
    E -- yes --> F["Debit the sender, save as PENDING, commit"]
    F --> G["Save the attempt number, then call the bank<br/>with a timeout"]
    G -- "bank confirms" --> H["Credit the receiver: COMPLETED"]
    G -- "timeout" --> S{"Ask the bank:<br/>did you get it?"}
    S -- "yes" --> H
    S -- "no, or no answer;<br/>attempts left" --> W["Wait, longer each time"] --> G
    S -- "no, out of attempts" --> I["FAILED, refund the sender: REVERSED"]
    S -- "no answer, out of attempts" --> U["UNKNOWN: the money stays held"]
    U -. "reconciliation asks again later" .-> S
    H --> J["201: the payment"]
    I --> J
    U --> J
    J --> K["After the response: fraud check"]
```

A timeout doesn't mean a payment failed: the bank may have moved the money and only its answer was lost.
So PayStream asks the bank before it refunds anything. When the bank can't be reached at all, the payment
becomes `UNKNOWN` and the money stays held. A background job asks the bank again every 30 seconds
(`RECONCILE_INTERVAL_SECONDS`), and an admin can ask straight away from the Admin review page. The bank
processes each payment reference once, so a resend after a timeout can't pay twice.

### Payment states

```mermaid
stateDiagram-v2
    [*] --> PENDING: sender debited
    PENDING --> COMPLETED: bank confirmed, receiver credited
    PENDING --> UNKNOWN: bank unreachable
    PENDING --> FAILED: bank never got it
    UNKNOWN --> COMPLETED: bank later confirms
    UNKNOWN --> FAILED: bank later says it never got it
    FAILED --> REVERSED: sender refunded
    COMPLETED --> [*]
    REVERSED --> [*]
```

Any other change of state raises an error.

| Status | Shown as | Where the money is |
|--------|----------|--------------------|
| `PENDING` | Processing | Taken from the sender, not yet with the receiver |
| `UNKNOWN` | Awaiting bank | Held. Not refunded until the bank says it never got the payment. |
| `COMPLETED` | Completed | With the receiver |
| `FAILED` | Failed | Passed through on the way to `REVERSED`; it is saved in the same commit as the refund, so money is never left held under it |
| `REVERSED` | Refunded | Back with the sender |

### What each guarantee protects against

| Problem | What PayStream does |
|---------|---------------------|
| A double click or a network retry pays twice | Every payment carries an `Idempotency-Key`. The web app keeps the same key while the details are unchanged, and a repeated key returns the first result. |
| Two payments at once overdraw an account | `SELECT ... FOR UPDATE` locks the sender's row, and a `CHECK (balance_cents >= 0)` constraint backs it up |
| The bank's answer is lost | The bank is asked before any refund. Unanswered payments stay held until reconciliation learns the outcome. |
| Two reconciliations of one payment | The transaction row is locked, so only one of them credits or refunds |
| Someone else's phone sends money | Payments need the account's transaction PIN; five wrong tries pause payments for 15 minutes |
| Fraud checks slow payments down | They run after the response, flag payments for review and never block one |

The fraud rules are `amount_threshold` (at least `FRAUD_AMOUNT_THRESHOLD_CENTS`) and `high_velocity` (more
than `FRAUD_VELOCITY_MAX` payments from one wallet within `FRAUD_VELOCITY_WINDOW_SECONDS`).

All money is stored and computed as integer cents, in the API and in the web app. Floating point is never
used for an amount.

## Sign-in and security

- Passwords and PINs are hashed with Argon2. Five wrong passwords lock sign-in for 15 minutes.
- Signing in returns a 15-minute access token, which the web app keeps in memory only, and sets a refresh
  token in an `httpOnly`, `SameSite=Strict` cookie scoped to `/api/v1/auth`. Each refresh replaces the
  refresh token; reusing an old one signs out every session that came from the same sign-in.
- Refresh and sign-out also need the `X-Requested-With: paystream-web` header, which another site's form
  can't send.
- Changing your password signs out your other sessions.
- Every endpoint that touches money or personal data needs a signed-in user, and only returns that user's
  own wallet, transactions and beneficiaries. Another user's transaction looks the same as one that doesn't
  exist (`404`). Admin endpoints need the `admin` role.
- Responses carry `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy` and `Permissions-Policy` (camera allowed for this site only, for QR scanning). API
  responses are `Cache-Control: no-store`.
- QR codes only open PayStream's own `/pay` links or bare handles. A code pointing anywhere else is refused.

## Setup

All commands are PowerShell and run from the repository root.

### Option 1: Local, with SQLite

Requires Python 3.11 or later and Node.js 20.19 or later (`node --version`). `py -0` lists the installed Python versions; replace
`3.13` below with any of them that is 3.11 or later.

```powershell
py -3.13 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
npm --prefix frontend ci
```

```powershell
npm --prefix frontend run build
```

```powershell
.venv\Scripts\uvicorn app.main:app --reload
```

Open http://localhost:8000. The API serves the built web app, so one server is enough.

The database is the file `paystream.db` in the repository root. On startup the app brings its tables up
to date with Alembic migrations (an existing 0.1 database keeps its data), adds the sample accounts, and,
in development, the demo users below. Delete `paystream.db` to start again from scratch.

**While working on the web app**, run the API as above and, in a second window, the Vite dev server, which
reloads on every change and passes `/api` calls through to the API:

```powershell
npm --prefix frontend run dev
```

Then open http://localhost:5173.

### Option 2: Docker, with Oracle

Requires Docker Desktop.

```powershell
docker compose up --build
```

This builds the web app, starts Oracle Database Free (`gvenzl/oracle-free:23-slim-faststart`) and the API.
On the first start, Oracle needs a minute or two before the API comes up. The app is ready when the log
shows `Application startup complete`, at http://localhost:8000. `docker compose down` removes the
containers and the Oracle data with them.

### Demo accounts (local development only)

In development (`APP_ENV=development`, the default), the first start creates these users. Every demo
name ends in "(demo)" and every email is at `demo.example.com`. Outside development the demo seed
refuses to run.

| Email | Handle | Role |
|-------|--------|------|
| `alice@demo.example.com` | `@alice` | user, with the most history |
| `bob@demo.example.com` | `@bob` | user |
| `carol@demo.example.com` | `@carol` | user |
| `dave@demo.example.com` | `@dave` | user |
| `admin@demo.example.com` | `@ada-admin` | admin |

The password for all of them is `paystream-demo-1` (change it with `DEMO_PASSWORD` before the first start),
and the transaction PIN is `1234`. The demo shop's wallet is `@cornercafe`.

The demo data includes 19 payments with completed, refunded and held outcomes, one payment the fraud
rules flag, and a few saved beneficiaries. The held payment is resolved by the first reconciliation pass,
30 seconds after startup; to keep it held for a demo of the Admin review page, start the server with
`RECONCILE_INTERVAL_SECONDS=0`.

## Configuration

Settings come from environment variables, read once at startup in `app/config.py`. All are optional in
development.

| Variable | Default | Meaning |
|----------|---------|---------|
| `APP_ENV` | `development` | Anything else turns off the demo seed and requires `JWT_SECRET` |
| `JWT_SECRET` | random per run in development | Signs access tokens. Required outside development. Without it, restarting the server signs everyone out. |
| `COOKIE_SECURE` | `false` | Set to `true` when serving over HTTPS |
| `DATABASE_URL` | `sqlite:///./paystream.db` | SQLAlchemy URL. `docker-compose.yml` points it at Oracle. |
| `ACCESS_TOKEN_MINUTES` | `15` | Access token lifetime |
| `REFRESH_TOKEN_DAYS` | `7` | How long a session lasts without use |
| `LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCK_MINUTES` | `5`, `15` | Wrong passwords before sign-in is paused, and for how long |
| `PIN_MAX_ATTEMPTS`, `PIN_LOCK_MINUTES` | `5`, `15` | The same for the transaction PIN |
| `SETTLEMENT_TIMEOUT_SECONDS` | `2` | Timeout for each bank call |
| `SETTLEMENT_MAX_ATTEMPTS` | `3` | Bank calls before a payment the bank never got is refunded |
| `SETTLEMENT_BACKOFF_SECONDS` | `0.5` | Waits `backoff × attempt` seconds between attempts |
| `BANK_TIMEOUT_RATE` | `0.1` | Share of simulated bank calls that hang (`0` to `1`) |
| `RECONCILE_INTERVAL_SECONDS` | `30` | How often held payments are rechecked. `0` turns the job off. |
| `FRAUD_AMOUNT_THRESHOLD_CENTS` | `1000000` | Flags payments of at least this amount ($10,000) |
| `FRAUD_VELOCITY_MAX`, `FRAUD_VELOCITY_WINDOW_SECONDS` | `5`, `60` | Flags a wallet with more payments than this in the window |
| `DEMO_TOPUP_MAX_CENTS` | `100000` | Largest single "Add demo funds" ($1,000) |
| `SEED_DEMO_DATA` | `true` | Development only: create the demo users and payments |
| `DEMO_PASSWORD` | `paystream-demo-1` | Development only: the demo users' password |
| `TEST_DATABASE_URL` | unset | Tests only: run the suite against this database |

To set one for a local run, assign it in the same PowerShell window before starting the server:

```powershell
$env:BANK_TIMEOUT_RATE = "1"
.venv\Scripts\uvicorn app.main:app --reload
```

## API

Interactive documentation is at http://localhost:8000/docs. All amounts are integer cents, and all times
are UTC. Errors come back as `{"detail": "..."}`, or for invalid fields FastAPI's list of field errors.

Sign in and keep the access token, in PowerShell:

```powershell
$login = Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/auth/login -ContentType "application/json" -Body '{"email":"alice@demo.example.com","password":"paystream-demo-1"}'
$auth = @{ Authorization = "Bearer $($login.access_token)" }
```

Check the wallet, then send $25.00 to `@bob`. Run the payment twice: the second time nothing is charged
and the original payment comes back.

```powershell
Invoke-RestMethod -Uri http://localhost:8000/api/v1/wallet -Headers $auth
```

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/payments -Headers ($auth + @{"Idempotency-Key"="readme-1"}) -ContentType "application/json" -Body '{"to_handle":"bob","amount_cents":2500,"description":"Lunch","pin":"1234"}'
```

| Area | Endpoints |
|------|-----------|
| Sign-in | `POST /api/v1/auth/register`, `/login`, `/refresh`, `/logout` |
| Profile | `GET` and `PATCH /api/v1/me`, `POST /api/v1/me/password`, `PUT /api/v1/me/pin` |
| Wallet | `GET /api/v1/wallet`, `GET /api/v1/wallet/summary`, `POST /api/v1/wallet/top-up` |
| Payments | `GET /api/v1/recipients/{handle}`, `POST /api/v1/payments` |
| Transactions | `GET /api/v1/transactions` (filters, sorting, pages), `/export.csv`, `/{id}`, `/{id}/receipt.pdf` |
| Beneficiaries | `GET` and `POST /api/v1/beneficiaries`, `PATCH` and `DELETE /api/v1/beneficiaries/{id}`, `GET /api/v1/payees/recent` |
| Administration | `GET /api/v1/admin/review`, `POST /api/v1/admin/transactions/{id}/reconcile` |

`POST /api/v1/payments` and `POST /api/v1/wallet/top-up` need an `Idempotency-Key` header of 1 to 64
characters.

| Status | Cause |
|--------|-------|
| `401` | Not signed in, or the access token expired (refresh it) |
| `403` | Wrong PIN, or an admin endpoint called by a user |
| `404` | No such handle, or a transaction that isn't yours |
| `409` | No PIN set yet, a duplicate email, handle or beneficiary, or an `Idempotency-Key` reused for a different payment |
| `422` | Invalid input, insufficient balance, or paying yourself |
| `429` | Too many wrong passwords or PINs; try again later |

**The 0.1 API** (`POST /transfers`, `GET /transfers/{id}`, `GET /accounts...`, `GET /fraud/flagged`) still
works for existing clients, with the same request and response shapes, but now needs the same
`Authorization` header. Users can only send from, and read, their own wallet. Listing all accounts and the
fraud list are for admins.

## Project structure

```
app/
  main.py               FastAPI app: migrations, seeding, reconciliation job, security headers, serves the web app
  config.py             Settings from environment variables
  db.py                 Engine and sessions (SQLite takes a database lock in place of row locks)
  migrations.py         Runs Alembic on startup; adopts a 0.1 database without losing data
  seed.py               Sample accounts, and the development-only demo users and payments
  api/
    deps.py             Signed-in user, wallet and admin checks
    v1.py               The /api/v1 endpoints
    routes.py           The 0.1 endpoints
  models/__init__.py    Tables and enums
  schemas/__init__.py   Request and response models
  services/
    auth.py             Password and PIN hashing, lockouts, access and refresh tokens
    users.py            Registration and handles
    transfers.py        Idempotency check, sender row lock, funds reservation, demo top-ups
    settlement.py       Bank calls, timeouts, status checks, reconciliation, the state machine
    history.py          Transaction views, dashboard summary, filters, CSV export, PDF receipts
    fraud.py            Background fraud rules
  static/checkout.html  "Pay with PayStream" demo shop
alembic/                Database migrations (0001: the 0.1 schema, 0002: users and wallet features)
frontend/               React, TypeScript, Tailwind CSS web app (Vite)
  src/pages/            One file per page
  src/components/       Layout, design system and shared pieces
  src/lib/              API client, sign-in, money and payment-link helpers
tests/                  pytest suite
docker-compose.yml      Oracle Free and the app
Dockerfile              Builds the web app, then the API image that serves it
.gitlab-ci.yml          CI: lint, backend tests on SQLite and Oracle, web app checks and build
```

## Running tests

The backend tests use a fresh SQLite file for each test, so the app doesn't need to be running.

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\ruff check .
```

```powershell
.venv\Scripts\ruff format --check .
```

The web app's type check and unit tests:

```powershell
npm --prefix frontend run typecheck
```

```powershell
npm --prefix frontend test
```

Against Oracle, which is the only run that exercises real `SELECT ... FOR UPDATE` row locks:

```powershell
docker compose up -d oracle
$env:TEST_DATABASE_URL = "oracle+oracledb://paystream:paystream@localhost:1521/?service_name=FREEPDB1"
.venv\Scripts\python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
```

The Oracle run drops and recreates the tables, which wipes the Docker app's data.
