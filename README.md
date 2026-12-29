# PayStream AI

PayStream AI is a simulated instant payment platform: a FastAPI and SQLAlchemy 2 backend (Oracle Database
in production, SQLite locally) with a React web app. People sign up, get a wallet and a handle, and pay
each other by handle or QR code.

Under the hood, every payment moves through an explicit state machine and is recorded in a double-entry
ledger. A bank timeout is never treated as a failure: the money stays reserved until a reconciliation
worker learns from the (simulated) bank what really happened. Payment events go out through a
transactional outbox to an in-process bus or Apache Kafka, Redis handles rate limits, sessions and caches,
Celery runs the background jobs, and people get live notifications over a WebSocket.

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
| Transaction history | Search, filter by date, amount, status and type, sort, page, export CSV, open details with the full status history, download a PDF receipt |
| Refunds | The recipient of a completed payment can give it back, confirmed with their PIN |
| Notifications | Live alerts for payments sent, received, waiting on the bank, returned, refunded and flagged; unread count, history, mark as read or unread |
| Beneficiaries | Save, rename and remove payees; recently paid people are suggested |
| Settings | Name, password, PIN, theme (light, dark or match device), notification choices |
| Operations (admins) | Reconciliation queue with counts, "Check with bank" and manual resolution with evidence; each payment's journals and bank checks; ledger verification; event delivery failures with retry; background job status; the audit log |

There is also a demo shop at `/checkout.html` that hands its payment over to PayStream.

## How a payment works

A payment happens in two steps. **Reserve:** move the money from the sender's available balance to their
reserved balance, and record the payment as `PENDING`. **Settle:** ask the bank to move it, then deliver
it to the receiver, or release the hold back to the sender only once the bank confirms it never got the
payment. Each step is one database transaction that writes the status change, the ledger journal, the
balances and the outgoing event together, so they can't disagree.

```mermaid
flowchart TD
    A["POST /api/v1/payments<br/>Idempotency-Key header, PIN in the body"] --> L{"Rate limit"}
    L -- "over the limit" --> R5["429 with Retry-After"]
    L -- ok --> P{"PIN correct?"}
    P -- no --> R0["403, or 429 after 5 wrong tries"]
    P -- yes --> B{"Key seen before?"}
    B -- "yes, same request" --> R1["200: the original payment<br/>Idempotent-Replayed: true<br/>nothing charged again"]
    B -- "yes, different request" --> R2["409 Conflict"]
    B -- no --> C["Lock the sender's wallet row<br/>SELECT ... FOR UPDATE"]
    C --> E{"Enough available?"}
    E -- no --> R4["422, nothing saved"]
    E -- yes --> F["PENDING + RESERVE journal<br/>+ payment.initiated in the outbox<br/>one commit"]
    F --> G["PROCESSING: call the bank with a timeout"]
    G -- "bank confirms" --> H["COMPLETED + SETTLE journal"]
    G -- "timeout" --> S{"Ask the bank:<br/>did you get it?"}
    S -- "yes" --> H
    S -- "no, attempts left" --> W["Wait, longer each time"] --> G
    S -- "no, out of attempts" --> I["FAILED, then REVERSED<br/>+ RELEASE journal, one commit"]
    S -- "no answer" --> U["UNKNOWN: the money stays reserved"]
    U -. "reconciliation worker asks again,<br/>with exponential backoff" .-> S
    H --> J["201: the payment"]
    I --> J
    U --> J
```

A timeout doesn't mean a payment failed: the bank may have moved the money and only its answer was lost.
So PayStream asks the bank before it releases anything. When the bank can't be reached, the payment
becomes `UNKNOWN` and the money stays reserved. The reconciliation worker asks again after 30 seconds,
then 60, 120 and so on up to an hour (`RECONCILE_BACKOFF_*`); after 10 unanswered checks the payment is
marked for review. An admin can ask the bank at any time, or record an outcome from outside evidence (a
bank statement, say), from the Operations page. Even then the bank is asked first, and its answer wins.
The bank processes each payment reference once, so a resend after a timeout can't pay twice.

### Payment states

```mermaid
stateDiagram-v2
    [*] --> INITIATED: request received
    INITIATED --> VALIDATING: PIN, recipient, limits
    VALIDATING --> PENDING: money reserved
    PENDING --> PROCESSING: sent to the bank
    PENDING --> CANCELLED: never reached the bank
    PROCESSING --> COMPLETED: bank confirmed
    PROCESSING --> UNKNOWN: bank didn't answer
    PROCESSING --> FAILED: bank never got it
    UNKNOWN --> COMPLETED: bank later confirms
    UNKNOWN --> FAILED: bank later says it never got it
    FAILED --> REVERSED: hold released
    COMPLETED --> REFUND_PENDING: recipient refunds
    REFUND_PENDING --> REFUNDED: money back with the sender
    CANCELLED --> [*]
    REVERSED --> [*]
    REFUNDED --> [*]
```

The allowed changes are a table in `app/services/lifecycle.py`, and every change goes through one
function that checks it, so any other change raises an error. Each change is saved in
`transaction_events` (from, to, reason, who, request ID), which the payment page shows as its status
history. A request rejected before `PENDING` (wrong PIN, not enough money) rolls back and leaves nothing.

| Status | Shown as | Where the money is |
|--------|----------|--------------------|
| `PENDING`, `PROCESSING` | Processing | Reserved: out of the sender's available balance, not yet with the receiver |
| `UNKNOWN` | Awaiting bank | Reserved. Not released until the bank says it never got the payment. |
| `COMPLETED` | Completed | With the receiver |
| `FAILED` | Failed | Saved in the same commit as `REVERSED`, so money is never left held under it |
| `REVERSED` | Returned | Back with the sender |
| `CANCELLED` | Cancelled | Back with the sender: the payment was stuck before it reached the bank |
| `REFUND_PENDING` | Refunding | Reserved in the receiver's wallet, on its way back |
| `REFUNDED` | Refunded | Back with the sender |

A payment left `PENDING` or `PROCESSING` for 2 minutes (`STUCK_AFTER_SECONDS`) means the request handling
it crashed. The reconciliation worker picks it up: `PENDING` is cancelled, and `PROCESSING` is resolved
by asking the bank, like `UNKNOWN`.

### Simulated bank scenarios

Amounts ending in these cents always play out the same way, so every path can be tried in the web app:

| Amount ends in | What the bank does | What you see |
|----------------|--------------------|--------------|
| `.61` (e.g. $5.61) | Never receives the payment | Returned to you after the retries |
| `.62` | Pays it, but its reply is lost | Completed after the first status check |
| `.63` | Accepts it, settles it a minute later (`BANK_DELAY_SECONDS`) | Awaiting bank, then completed by reconciliation |
| `.64` | Is down for a minute (`BANK_OUTAGE_SECONDS`) | Awaiting bank, then returned once the bank answers again |

Any other amount goes through at once (or hangs with probability `BANK_TIMEOUT_RATE`, default 0). The
bank's records are a table of their own (`sim_bank_payments`), written in the bank's own transactions, so
they survive restarts.

### The double-entry ledger

Every movement of money is one journal of balanced ledger entries: debits equal credits, or nothing is
written. Each wallet has two ledger accounts, AVAILABLE and RESERVED. Two system accounts back them:
CASH (the simulated pooled funds) and SETTLEMENT (money passing through the bank). At all times
CASH + SETTLEMENT equals the sum of every wallet.

| Journal | When | Entries |
|---------|------|---------|
| `RESERVE` | Payment accepted | Dr sender available, Cr sender reserved |
| `SETTLE` | Payment completed | Dr sender reserved, Cr settlement; Dr settlement, Cr receiver available |
| `RELEASE` | Failed or cancelled (undoes `RESERVE`) | Dr sender reserved, Cr sender available |
| `REFUND_HOLD` | Refund started | Dr receiver available, Cr receiver reserved |
| `REFUND` | Refund done (undoes `SETTLE`) | Dr receiver reserved, Cr sender available |
| `OPENING` | Wallet's ledger opened (and demo funds) | Dr cash, Cr wallet available |

- **Immutable.** Journals and entries are never updated or deleted, enforced in the ORM and by database
  triggers. Mistakes are undone with compensating journals that point at the journal they reverse.
- **Posted once.** Each journal's reference is the payment's reference plus the step
  (`PS-00000042:SETTLE`) and is unique, so two workers can't post the same step twice.
- **Consistent.** Entries, ledger balances and the wallet's balance columns are written in the same
  database transaction. `CHECK` constraints stop any wallet balance, available or reserved, from going
  negative.
- **Verifiable.** `GET /api/v1/admin/ledger/verify` (the Ledger tab) recomputes every balance from the
  entries and reports any journal that doesn't balance or balance that doesn't match.

### What each guarantee protects against

| Problem | What PayStream does |
|---------|---------------------|
| A double click or a network retry pays twice | Every payment carries an `Idempotency-Key`. The web app keeps the same key while the details are unchanged, and a repeated key returns the first result. |
| Two payments at once spend the same money | `SELECT ... FOR UPDATE` locks the sender's wallet row; `CHECK` constraints on the balances back it up. Balance updates touch rows in ascending id order, so two payments between the same wallets queue instead of deadlocking, and a deadlock or lock timeout the database reports is retried. |
| The bank's answer is lost | The bank is asked before any release. Unanswered payments stay reserved until reconciliation learns the outcome. |
| Two reconciliations of one payment | The transaction row is locked and the journal reference is unique, so only one of them settles or releases |
| The API crashes mid-payment | Stuck payments are found and finished by the reconciliation worker |
| The event bus is down | Payments don't wait for it. Events are saved in the outbox in the payment's own commit and published later. |
| An event arrives twice | Every consumer records the event IDs it has processed, in the same commit as its work, and skips repeats |
| Someone else's phone sends money | Payments need the account's transaction PIN; five wrong tries pause payments for 15 minutes |

The fraud rules are `amount_threshold` (at least `FRAUD_AMOUNT_THRESHOLD_CENTS`) and `high_velocity` (more
than `FRAUD_VELOCITY_MAX` payments from one wallet within `FRAUD_VELOCITY_WINDOW_SECONDS`). They run after
the response, flag payments for review, publish `fraud.detected`, and never block a payment.

All money is stored and computed as integer cents, in the API and in the web app. Floating point is never
used for an amount.

## Events, background jobs and live notifications

```mermaid
flowchart LR
    API["API request<br/>(one DB transaction)"] -->|"status, journal,<br/>outbox row"| DB[("Database")]
    DB --> PUB["Outbox publisher<br/>(job)"]
    PUB -->|"EVENT_BUS=memory"| MEM["In-process bus"]
    PUB -->|"EVENT_BUS=kafka"| K[["Kafka topics"]]
    MEM --> C["Consumers:<br/>notifier, delivery,<br/>reconciliation-scheduler"]
    K --> C
    C -->|"notification rows,<br/>processed_events"| DB
    C -->|"Redis pub/sub"| WS["WebSocket in<br/>every API process"]
    WS --> B["Browser: toast,<br/>unread count, refetch"]
    C -. "after 3 failures" .-> DLQ["dead_letters table<br/>+ topic.dlq"]
```

| Topic | Published when |
|-------|----------------|
| `payment.initiated` | A payment is accepted and its money reserved |
| `payment.completed` | A payment completes |
| `payment.failed` | A payment fails or is cancelled |
| `payment.reversed` | A failed payment's hold is released, or a payment is refunded |
| `fraud.detected` | The fraud rules flag a payment |
| `notification.requested` | A notification is created (for email delivery) |
| `reconciliation.requested` | A payment becomes `UNKNOWN` |

- **Transactional outbox.** An event is a row in `outbox_events`, written in the same commit as the change
  it describes. A publisher job sends unpublished rows in order, with exponential backoff while the bus is
  down, and parks a row after 12 failed attempts. Every event carries an ID, a schema version and the
  request's correlation ID, and is validated against its schema before it is saved.
- **At-least-once delivery, idempotent consumers.** A consumer may see an event more than once; it records
  each event ID in `processed_events` in the same commit as its work and skips repeats. That makes the
  database effects happen once, but it is not exactly-once processing: an email copy could repeat. A
  consumer that fails 3 times sends the event to `dead_letters` (and the topic's `.dlq` on Kafka), which
  admins can retry from the Operations page; a job also retries them with backoff.
- **Money never depends on the bus.** Payments, the ledger and reconciliation read and write only the
  database. With Kafka down, payments complete and events wait in the outbox (tested).
- **Background jobs** (`app/jobs.py`): publish the outbox, reconcile due payments, retry dead letters,
  deliver email copies of notifications, and maintenance (removes expired refresh tokens and old
  processed-event records; never money or history).
  Each job takes a Redis lock, so running it twice at once is harmless. Locally they run on threads inside
  the API; in Docker, Celery runs them (`app/worker.py`), with retries and backoff.
- **Live notifications.** The web app opens a WebSocket with a single-use, 30-second ticket (never the
  access token, which would end up in logs). A new notification shows as a toast and refreshes the
  balances and lists it affects. Across several API processes, Redis pub/sub carries each notification to
  whichever process holds the person's socket.

### Redis

Redis holds short-lived state only, and never a balance: balances are read from the database, under a row
lock, for every payment.

| Use | Keys and lifetime |
|-----|-------------------|
| Rate limits | `paystream:rl:{action}:{hash}`, a sliding window per action (table below) |
| Signed-out sessions | A sign-out ends that session's access tokens at once; a password change ends all of them |
| WebSocket tickets | Single use, 30 seconds |
| Dashboard summary cache | 30 seconds, dropped as soon as a payment touches the wallet |
| Job locks and last-run status | Held while a job runs; status kept for a day |
| Live notifications | Pub/sub channel between API processes |

Without `REDIS_URL` (the local default) the same features run in memory, which is right for one API
process. If Redis is configured but stops answering, PayStream falls back to memory, logs a warning and
reports `store: down` in `/health/ready`.

## Sign-in and security

- Passwords and PINs are hashed with Argon2. Five wrong passwords lock sign-in for 15 minutes.
- Signing in returns a 15-minute access token, which the web app keeps in memory only, and sets a refresh
  token in an `httpOnly`, `SameSite=Strict` cookie scoped to `/api/v1/auth`. Each refresh replaces the
  refresh token; reusing an old one signs out every session that came from the same sign-in.
- Refresh and sign-out also need the `X-Requested-With: paystream-web` header, which another site's form
  can't send.
- Changing your password signs out every session, including access tokens already issued; signing out
  ends that session's access token at once.
- Rate limits per action, in Redis, answered with `429` and `Retry-After`: sign-in 10 a minute per address
  and email, registration 5 per 10 minutes, token refresh 60 a minute, payments 30 a minute, demo funds and
  refunds 10 a minute, WebSocket tickets 30 a minute.
- An audit log records sign-ins (successful, failed and locked), registrations, sign-outs, password and
  PIN changes, wrong PINs, payments, refunds, demo funds, admin checks, resolutions and retries, and
  refused admin requests, with who, the address, the outcome and the request ID. Details never include
  passwords, PINs, tokens or cookies.
- Every response carries an `X-Request-ID` (yours, if you send one), which also appears in logs, audit
  entries, ledger journals and events. Request logs carry the method, path, status and duration, never
  request bodies, query strings, passwords, PINs or tokens (tested); `LOG_FORMAT=json` writes one JSON
  object per line.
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
.venv\Scripts\uvicorn app.main:app --reload --no-access-log
```

Open http://localhost:8000. The API serves the built web app, so one server is enough: background jobs run
on threads inside it, events go through the in-process bus, and Redis isn't needed. (`--no-access-log`
keeps uvicorn from logging query strings; PayStream logs each request itself.)

The database is the file `paystream.db` in the repository root. On startup the app brings its tables up
to date with Alembic migrations (an existing 0.1 database keeps its data), adds the sample accounts, and,
in development, the demo users below. Delete `paystream.db` to start again from scratch.

**While working on the web app**, run the API as above and, in a second window, the Vite dev server, which
reloads on every change and passes `/api` calls through to the API:

```powershell
npm --prefix frontend run dev
```

Then open http://localhost:5173.

### Option 2: Docker, with Oracle, Redis, Celery and optionally Kafka

Requires Docker Desktop. Copy `.env.example` to `.env` if you want to change any setting.

```powershell
docker compose up --build
```

This builds the web app into the API image and starts Oracle Database Free, Redis, the API, a Celery
worker and the Celery scheduler. On the first start, Oracle needs a minute or two before the API comes
up; the API applies the migrations, and the workers start once it is healthy. The app is at
http://localhost:8000.

Optional profiles add the heavier services:

```powershell
$env:EVENT_BUS = "kafka"; docker compose --profile kafka up --build
```

adds a single-node Kafka broker (KRaft) and the event consumers, and switches the outbox publisher to
Kafka.

```powershell
$env:SMTP_HOST = "mailpit"; docker compose --profile mail up --build
```

adds Mailpit, which catches email copies of notifications at http://localhost:8025.

```powershell
docker compose --profile dev up web-dev
```

runs the Vite dev server with hot reload at http://localhost:5173, against the API container.

`docker compose down` removes the containers and the Oracle data with them.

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

The demo data includes 20 payments, one payment the fraud rules flag, and a few saved beneficiaries. Most
completed; one was returned because the bank never got it. Two are held for the bank when the app first
starts: "Bike repair" ($25.63) settles about a minute later, and "Plants" ($40.64) waits out a bank outage
and is then returned. Reconciliation resolves both within about two minutes; to keep them held for a demo
of the Operations page, start the server with `RECONCILE_INTERVAL_SECONDS=0`. Every demo payment has its
ledger journals, so the ledger verifies as balanced from the start.

## Configuration

Settings come from environment variables, read once at startup in `app/config.py`. All are optional in
development.

| Variable | Default | Meaning |
|----------|---------|---------|
| `APP_ENV` | `development` | Anything else turns off the demo seed and requires `JWT_SECRET` |
| `JWT_SECRET` | random per run in development | Signs access tokens. Required outside development. Without it, restarting the server signs everyone out. |
| `COOKIE_SECURE` | `false` | Set to `true` when serving over HTTPS |
| `DATABASE_URL` | `sqlite:///./paystream.db` | SQLAlchemy URL. `docker-compose.yml` points it at Oracle. |
| `REDIS_URL` | unset | Redis for rate limits, sessions, caches, job locks and live notifications. Unset uses memory (one process only). |
| `RUN_JOBS_IN_PROCESS` | `true` | Run background jobs on threads in the API. Docker sets `false` and runs Celery. |
| `EVENT_BUS` | `memory` | `memory` or `kafka` |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Kafka brokers, when `EVENT_BUS=kafka` |
| `OUTBOX_MAX_ATTEMPTS` | `12` | Publish attempts before an outbox event is parked |
| `CONSUMER_MAX_ATTEMPTS` | `3` | Tries before a consumer dead-letters an event |
| `SMTP_HOST`, `SMTP_PORT` | unset, `1025` | Send email copies of notifications (Mailpit locally). Unset: in-app only. |
| `RATE_LIMIT_ENABLED` | `true` | Turn the per-action rate limits off (for load tests) |
| `SUMMARY_CACHE_SECONDS` | `30` | Dashboard summary cache lifetime |
| `LOG_FORMAT` | `text` | `json` for one JSON object per line |
| `ACCESS_TOKEN_MINUTES` | `15` | Access token lifetime |
| `REFRESH_TOKEN_DAYS` | `7` | How long a session lasts without use |
| `LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCK_MINUTES` | `5`, `15` | Wrong passwords before sign-in is paused, and for how long |
| `PIN_MAX_ATTEMPTS`, `PIN_LOCK_MINUTES` | `5`, `15` | The same for the transaction PIN |
| `SETTLEMENT_TIMEOUT_SECONDS` | `2` | Timeout for each bank call |
| `SETTLEMENT_MAX_ATTEMPTS` | `3` | Bank calls before a payment the bank never got is refunded |
| `SETTLEMENT_BACKOFF_SECONDS` | `0.5` | Waits `backoff × attempt` seconds between attempts |
| `BANK_TIMEOUT_RATE` | `0` | Share of ordinary simulated bank calls that hang (`0` to `1`) |
| `BANK_DELAY_SECONDS`, `BANK_OUTAGE_SECONDS` | `60`, `60` | How long the `.63` and `.64` scenarios last |
| `RECONCILE_INTERVAL_SECONDS` | `30` | How often the reconciler looks for payments due a check. `0` turns it off. |
| `RECONCILE_BACKOFF_BASE_SECONDS`, `RECONCILE_BACKOFF_MAX_SECONDS` | `30`, `3600` | Gaps between checks of one payment: base, doubling, up to the cap |
| `RECONCILE_MAX_ATTEMPTS` | `10` | Unanswered checks before a payment needs review |
| `STUCK_AFTER_SECONDS` | `120` | `PENDING` or `PROCESSING` this long counts as stuck |
| `FRAUD_AMOUNT_THRESHOLD_CENTS` | `1000000` | Flags payments of at least this amount ($10,000) |
| `FRAUD_VELOCITY_MAX`, `FRAUD_VELOCITY_WINDOW_SECONDS` | `5`, `60` | Flags a wallet with more payments than this in the window |
| `DEMO_TOPUP_MAX_CENTS` | `100000` | Largest single "Add demo funds" ($1,000) |
| `SEED_DEMO_DATA` | `true` | Development only: create the demo users and payments |
| `DEMO_PASSWORD` | `paystream-demo-1` | Development only: the demo users' password |
| `TEST_DATABASE_URL` | unset | Tests only: run the suite against this database |

To set one for a local run, assign it in the same PowerShell window before starting the server:

```powershell
$env:BANK_TIMEOUT_RATE = "1"
.venv\Scripts\uvicorn app.main:app --reload --no-access-log
```

`.env.example` lists the settings worth knowing, with notes. Never commit a `.env` file; `.gitignore`
excludes it.

## API

Interactive documentation is at http://localhost:8000/docs. All amounts are integer cents, and all times
are UTC. Every error has the same shape: `detail` as before (a message, or FastAPI's list of field
errors), plus `error` with a stable code, a readable message and the request ID to quote to support:

```json
{"detail": "Your balance is too low for this payment.", "error": {"code": "invalid_request", "message": "Your balance is too low for this payment.", "request_id": "3f2c9e0a51d84b6e9a7d0c4f2e81b5a3"}}
```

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
| Transactions | `GET /api/v1/transactions` (filters, sorting, pages), `/export.csv`, `/{id}`, `/{id}/timeline`, `/{id}/receipt.pdf`, `POST /{id}/refund` |
| Beneficiaries | `GET` and `POST /api/v1/beneficiaries`, `PATCH` and `DELETE /api/v1/beneficiaries/{id}`, `GET /api/v1/payees/recent` |
| Notifications | `GET /api/v1/notifications` (pages, unread only), `/unread-count`, `PATCH /{id}`, `POST /read-all`, `POST /ws-ticket`, WebSocket `/ws?ticket=` |
| Administration | `GET /api/v1/admin/review`, `/reconciliation`, `/transactions/{id}` (journals, checks, bank record), `POST /transactions/{id}/reconcile`, `POST /transactions/{id}/resolve`, `GET /ledger/verify`, `/dead-letters`, `POST /dead-letters/{id}/retry`, `GET /audit`, `/system` |
| Health | `GET /health/live` (the process is up), `GET /health/ready` (database, Redis, event bus and outbox backlog; `503` when the database or Redis is down) |

`POST /api/v1/payments` and `POST /api/v1/wallet/top-up` need an `Idempotency-Key` header of 1 to 64
characters.

| Status | Cause |
|--------|-------|
| `401` | Not signed in, or the access token expired (refresh it) |
| `403` | Wrong PIN, or an admin endpoint called by a user |
| `404` | No such handle, or a transaction that isn't yours |
| `409` | No PIN set yet, a duplicate email, handle or beneficiary, an `Idempotency-Key` reused for a different payment, a payment already refunded, or a payment not waiting on the bank |
| `422` | Invalid input, insufficient balance (also for a refund the receiver has already spent), or paying yourself |
| `429` | Rate limit reached, or too many wrong passwords or PINs. `Retry-After` says how many seconds to wait. |

**The 0.1 API** (`POST /transfers`, `GET /transfers/{id}`, `GET /accounts...`, `GET /fraud/flagged`) still
works for existing clients, with the same request and response shapes, but now needs the same
`Authorization` header. Users can only send from, and read, their own wallet. Listing all accounts and the
fraud list are for admins.

## Project structure

```
app/
  main.py               FastAPI app: migrations, seeding, jobs, request IDs, error format, health, security headers, web app
  config.py             Settings from environment variables, checked on startup outside development
  context.py            The request's correlation ID, for logs, events and journals
  db.py                 Engine and sessions, deadlock retries, after-commit hooks
  logging_setup.py      Text or JSON logs, with request IDs
  migrations.py         Runs Alembic on startup; adopts a 0.1 database without losing data
  seed.py               Sample accounts, and the development-only demo users and payments
  jobs.py               Background jobs, their locks and status; runs them in-process when asked
  worker.py             Celery app and schedule for the same jobs
  realtime.py           WebSocket connections and Redis pub/sub between API processes
  api/
    deps.py             Signed-in user, wallet and admin checks
    limits.py           Rate limits
    v1.py               The /api/v1 endpoints
    notifications.py    Notification list, read state, WebSocket
    admin.py            Reconciliation, ledger, dead letters, audit log, system status
    routes.py           The 0.1 endpoints
  events/
    schemas.py          Topics and event schemas
    outbox.py           Writes events in the caller's transaction
    publisher.py        Publishes the outbox, with backoff
    bus.py              In-process bus and Kafka producer
    consumers.py        Idempotent processing, retries, dead letters
    handlers.py         Notifications, email delivery, reconciliation requests
    kafka_worker.py     Runs the consumers against Kafka
  infra/store.py        Redis, or memory: rate limits, sessions, tickets, caches, locks, pub/sub
  models/               Tables and enums; hooks.py keeps journals and history append-only
  schemas/__init__.py   Request and response models
  services/
    auth.py             Password and PIN hashing, lockouts, access and refresh tokens, session revocation
    users.py            Registration and handles
    transfers.py        Idempotency check, wallet row locks, reservation, demo top-ups
    lifecycle.py        The state machine: allowed changes, history, outbox topics
    ledger.py           Double-entry journals, posting, verification
    settlement.py       Bank calls, status checks, reconciliation with backoff, stuck payments, manual resolution
    bank.py             The simulated bank and its scenarios
    refunds.py          Refunds as compensating journals
    notifications.py    Creating and reading notifications
    audit.py            The audit log, with secrets stripped
    history.py          Transaction views, timelines, dashboard summary, filters, CSV, PDF receipts
    fraud.py            Background fraud rules
  static/checkout.html  "Pay with PayStream" demo shop
alembic/                Migrations (0001: the 0.1 schema, 0002: users and wallets, 0003: ledger and reliability)
frontend/               React, TypeScript, Tailwind CSS web app (Vite)
  src/pages/            One file per page
  src/components/       Layout, design system and shared pieces
  src/lib/              API client, sign-in, live notifications, money and payment-link helpers
tests/                  pytest suite
docker-compose.yml      Oracle, Redis, API, Celery; profiles for Kafka, Mailpit and the dev server
Dockerfile              Builds the web app, then the API image that serves it (also used by the workers)
.env.example            Settings worth knowing, with notes
.gitlab-ci.yml          CI: lint, backend tests on SQLite and Oracle, web app checks and build
```

## Running tests

The backend tests use a fresh SQLite file for each test, so the app doesn't need to be running. Redis is
simulated with `fakeredis` and Kafka with librdkafka's built-in mock cluster, so neither needs to be
installed.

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
