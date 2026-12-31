# PayStream architecture

One FastAPI application, split into modules rather than microservices: a payment, its ledger entries and its
event must commit together, and one database transaction does that without distributed coordination.

```mermaid
flowchart LR
    B["Web app<br/>React"] -->|"REST, WebSocket"| API
    S["A shop's server"] -->|"test API key"| API
    subgraph APP["FastAPI (one image)"]
      API["API"] --> SVC["Services: payments, ledger,<br/>fraud, gateway, insights"]
      API --> AG["LangGraph assistant<br/>read-only tools"]
      SVC --> ML["XGBoost +<br/>Isolation Forest"]
    end
    AG -.-> OL["Ollama (optional)"]
    SVC --> DB[("Oracle, or<br/>SQLite locally")]
    SVC --> BANK["Simulated bank"]
    API --> R[("Redis<br/>or memory")]
    W["Background jobs<br/>Celery or in-process"] --> DB
    W -->|outbox| K[["Kafka or<br/>in-process bus"]] --> C["Consumers"] --> DB
    W -->|"signed webhooks"| S
    P["Prometheus, Grafana,<br/>Jaeger (optional)"] -.-> API
```

## Decisions and their costs

| Decision | Why | Cost |
|---|---|---|
| Reserve, then settle | Money can't be spent twice while the bank decides | Several commits per payment |
| A timeout becomes `UNKNOWN`, never `FAILED` | The bank may have paid | Money can stay reserved until the bank answers |
| Transactional outbox | An event exists exactly when its change does | Delivery is at least once, so consumers skip repeats |
| Balances stored beside the ledger | Fast reads under one row lock | The two must match; `ledger/verify` checks |
| Merchant payments are ordinary payments | One path for fraud, ledger and reconciliation | Merchants wait for the same checks |
| Webhook secrets derived from one key | No secret stored per endpoint | Changing `WEBHOOK_SIGNING_KEY` changes them all |
| SQLite locally, Oracle in Docker | Runs with nothing installed | One writer at a time locally |

On SQLite, a write takes the lock when it begins, which stands in for `SELECT ... FOR UPDATE`. `GET` requests
begin as reads on a snapshot (write-ahead log), so they never wait for a payment. PIN hashing and fraud scoring
happen outside the write lock.

## Tables

The main ones; the full schema is in `app/models/` and `alembic/versions/`.

```mermaid
erDiagram
    users ||--o| accounts : "has a wallet"
    users ||--o| merchants : "may own"
    merchants ||--|| accounts : "has a business wallet"
    accounts ||--o{ transactions : "pays or receives"
    transactions ||--o{ transaction_events : "status history"
    transactions ||--o{ journals : "recorded as"
    journals ||--|{ ledger_entries : "debits = credits"
    accounts ||--o{ ledger_accounts : "available, reserved"
    ledger_accounts ||--o{ ledger_entries : ""
    transactions ||--o| risk_assessments : "scored once"
    transactions ||--o{ fraud_reviews : "decisions"
    merchants ||--o{ api_keys : "SHA-256 only"
    merchants ||--o{ payment_links : ""
    merchants ||--o{ payment_intents : ""
    payment_intents ||--o{ checkout_sessions : ""
    payment_intents |o--o{ transactions : "tries to pay"
    merchants ||--o{ webhook_endpoints : ""
    merchants ||--o{ webhook_events : ""
    webhook_events ||--o{ webhook_deliveries : ""
    webhook_endpoints ||--o{ webhook_deliveries : ""
    users ||--o{ notifications : ""
    users ||--o{ budgets : ""
```

## The double-entry ledger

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

## What each guarantee protects against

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

Between reserving and settling, every payment is scored by the fraud check (see [Fraud scoring](README.md#fraud-scoring)).
A held payment stays reserved, so the ledger and the guarantees above don't change.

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
| `fraud.detected` | The fraud check scores a payment medium or above |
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

## Redis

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
  observability.py      Prometheus metrics and OpenTelemetry tracing
  realtime.py           WebSocket connections and Redis pub/sub between API processes
  api/
    deps.py             Signed-in user, wallet, admin and analyst checks
    limits.py           Rate limits
    v1.py               The /api/v1 endpoints
    notifications.py    Notification list, read state, WebSocket
    admin.py            Reconciliation, ledger, dead letters, audit log, system status
    admin_accounts.py   Admin overview, people and businesses, suspension
    merchant.py         A business owner's endpoints
    gateway.py          The test-key API, checkout pages and payment links
    routes.py           The 0.1 endpoints
    fraud.py            Fraud monitoring: overview, queues, cases, decisions, model card
    insights.py         Insights, categories and budgets
    wealth.py           Balance history, activity, health score, savings goals
    assistant.py        Assistant chat (streamed), conversations, models
  assistant/
    graph.py            The LangGraph workflow: guard, classify, agents, respond, validate
    tools.py            The read-only tools, scoped to one person
    intents.py          Question routing by rules, with the model as a fallback
    guard.py            Refuses money moves, other people, instruction overrides and SQL
    validate.py         Checks every figure in an answer against the tool data
    llm.py              Ollama and OpenAI-compatible models, and what is available
  ml/
    features.py         The 20 fraud features, the same for training and live payments
    dataset.py          The synthetic training data
    train.py            Split, preprocess, oversample, tune, calibrate, evaluate, save
    model.py            Loads a bundle; scores and explains a payment with SHAP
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
    gateway.py          Businesses, keys, intents, checkout sessions, settlements
    webhooks.py         Webhook signing, address checks, delivery and retries
    refunds.py          Refunds as compensating journals
    notifications.py    Creating and reading notifications
    audit.py            The audit log, with secrets stripped
    history.py          Transaction views, timelines, dashboard summary, filters, CSV, PDF receipts
    risk.py             The fraud check: score, bands, actions, holds, decisions, the rules fallback
    devices.py          Device ids, stored as keyed hashes
    insights.py         Categories, budgets, recurring and unusual spending
    wealth.py           Balance history, daily activity, health score, savings goals
  static/checkout.html  "Pay with PayStream" demo shop
perf/                   Load test
monitoring/             Prometheus, alert rules, Grafana dashboard
examples/               Python and JavaScript shop integrations
alembic/                Migrations (0001: the 0.1 schema, 0002: users and wallets, 0003: ledger and reliability,
                        0004: fraud scoring, insights and the assistant, 0005: savings goals, 0006: businesses)
ml/artifacts/fraud/     Trained model bundles with their metadata and metrics (synthetic data)
frontend/               React, TypeScript, Tailwind CSS web app (Vite)
  src/pages/            One file per page
  src/components/       Layout, design system and shared pieces
    fx/ three/ viz/     Motion and light, the 3D card and orb (loaded on demand), charts
    dashboard/ landing/ Dashboard tiles, landing page sections
  src/lib/              API client, sign-in, live notifications, money and payment-link helpers
  e2e/                  Playwright browser tests
tests/                  pytest suite
docker-compose.yml      Oracle, Redis, API, Celery; profiles for Kafka, Mailpit and the dev server
Dockerfile              Builds the web app, then the API image that serves it (also used by the workers)
.env.example            Settings worth knowing, with notes
.gitlab-ci.yml          CI: lint, backend tests on SQLite and Oracle, web app checks and build
```

