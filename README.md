# PayStream AI

![The PayStream AI landing page, with a 3D wallet card](docs/screenshots/landing.webp)

PayStream AI is a simulated instant payment platform: a FastAPI and SQLAlchemy 2 backend (Oracle Database
in production, SQLite locally) with a React web app. People sign up, get a wallet and a handle, and pay
each other by handle or QR code.

Under the hood, every payment moves through an explicit state machine and is recorded in a double-entry
ledger. A bank timeout is never treated as a failure: the money stays reserved until a reconciliation
worker learns from the (simulated) bank what really happened. Payment events go out through a
transactional outbox to an in-process bus or Apache Kafka, Redis handles rate limits, sessions and caches,
Celery runs the background jobs, and people get live notifications over a WebSocket.

Every payment is scored for fraud before the bank sees it, by an XGBoost model and an Isolation Forest
trained on synthetic data, with the rules as a fallback; risky payments are held for the payer to confirm,
for a short wait, or for a fraud analyst, who works from a monitoring page with SHAP explanations. People
see where their money goes on an Insights page with categories and budgets, and can ask a LangGraph
assistant about their own account. It runs on a free local model through Ollama, can only read, and
checks every figure in its answer against the data.

**The problem.** Instant payments fail in awkward ways: a bank answers late, a phone retries, two payments race
for the same balance, an event is lost. Each can lose or duplicate money. PayStream shows how to stay
correct through all of them, and proves it with tests.

**No real money moves.** Balances are simulated, the bank is simulated, and the app never asks for card
or bank details. Progress and measured results are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

A five-minute tour is in [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

## Screenshots

Taken from the app running locally with its demo data. Every name, balance and payment is simulated.

### Dashboard

Balance history, spending by category, a health score and quick actions.

![Dashboard with the wallet card, balance history and spending](docs/screenshots/dashboard.webp)

### Assistant

An answer from `qwen2.5:3b` running locally, with its figures checked against the account's data.

![The assistant answering how much was spent this month](docs/screenshots/assistant.webp)

### Fraud monitoring

For admins and fraud analysts. Each case shows what raised its score.

| Overview | One case |
|----------|----------|
| ![Fraud monitoring with a risk radar and the riskiest held payment](docs/screenshots/fraud-monitoring.webp) | ![A held payment scored 92, with the reasons behind the score](docs/screenshots/fraud-case.webp) |

### Payments and money

| Send money | Transactions |
|------------|--------------|
| ![Reviewing a payment before confirming it with the PIN](docs/screenshots/send.webp) | ![Transactions, with one payment opened to show its progress](docs/screenshots/transactions.webp) |

| Insights | Money flow |
|----------|------------|
| ![Insights for one month, with unusual spending pointed out](docs/screenshots/insights.webp) | ![The dashboard's money flow view](docs/screenshots/money-flow.webp) |

### Business, checkout and administration

| My business | Checkout |
|----------|------------|
| ![A demo business with its daily sales](docs/screenshots/business.webp) | ![The hosted checkout, marked Test mode](docs/screenshots/checkout.webp) |

| Developers | Operations |
|----------|------------|
| ![The developer page with example requests](docs/screenshots/developers.webp) | ![The administrator's overview](docs/screenshots/admin.webp) |

### On a phone

<p>
  <img src="docs/screenshots/phone-dashboard.webp" width="32%" alt="Dashboard on a phone">
  <img src="docs/screenshots/phone-send.webp" width="32%" alt="Send money on a phone">
  <img src="docs/screenshots/phone-transactions.webp" width="32%" alt="Transactions on a phone">
</p>

## What you can do

| In the web app | How |
|----------------|-----|
| Create an account, sign in, sign out | Email and password. Sessions renew quietly for 7 days. |
| See your wallet | A dashboard with three views: overview, money flow and activity. Balance history over a day to a year, spending by category, a financial health score with its parts, recent payments, security checks and a live feed |
| Savings goals | Set an amount and a date. Progress is money in minus money out since the goal was set; no money moves |
| Get around | Ctrl+K (or Cmd+K) finds pages, payments and people, starts a payment, or asks the assistant. Payments still need the review and your PIN |
| Send money | By handle, saved beneficiary or recent payee. Review, then confirm with your transaction PIN. |
| Receive money | Your handle and QR code, with an optional amount and note. Copy, download or share. |
| Scan and pay | Scan a PayStream QR code with the camera, or upload a photo of one |
| Add demo funds | Up to $1,000.00 at a time, from a simulated reserve |
| Transaction history | Search, filter by date, amount, status and type, sort, page, export CSV, open details with the full status history, download a PDF receipt |
| Refunds | The recipient of a completed payment can give it back, confirmed with their PIN |
| Security check | A payment that looks unusual for your account is held: confirm it was you with your PIN, wait out a short hold, or wait for the fraud team. You can cancel it while it's held. |
| Insights | Spending by category, income against spending, budgets with alerts at 80% and 100%, regular payments, unusual spending, your largest payments, your own categories |
| Assistant | Ask about your balance, spending, budgets, failed or suspicious payments, in plain words. Answers stream in, with cards linking to the payments. It can't move money. |
| Notifications | Live alerts for payments sent, received, waiting on the bank, returned, refunded and flagged; unread count, history, mark as read or unread |
| Beneficiaries | Save, rename and remove payees; recently paid people are suggested |
| My business | Open a business account, make payment links, see sales, refund customers, settle to your wallet |
| Developers | Test API keys, example requests, webhooks with delivery history and resend, failed requests |
| Settings | Name, password, PIN, notification choices |
| Fraud monitoring (admins and fraud analysts) | Payments scored and flagged, score distribution, daily trend, the held queue, each case with its reasons and history, approve or reject, the model's measured metrics |
| Operations (admins) | Platform overview; people and businesses with suspension; reconciliation queue with counts, "Check with bank" and manual resolution with evidence; each payment's journals and bank checks; ledger verification; event delivery failures with retry; background job status; the audit log |

There is also a demo shop at `/checkout.html` that hands its payment over to PayStream.

## Technology

| Part | Built with |
|---|---|
| Web app | React 19, TypeScript, Vite, Tailwind CSS, Radix UI, TanStack Query, Recharts, Framer Motion, three.js |
| API | Python, FastAPI, SQLAlchemy 2, Pydantic, Alembic, WebSockets |
| Data and events | Oracle or SQLite, Redis, Apache Kafka, Celery |
| Fraud and AI | XGBoost, scikit-learn, SHAP, LangGraph, Ollama |
| Quality and operations | Pytest, Vitest, Playwright, Locust, Ruff, ESLint, Docker Compose, GitHub Actions, Prometheus, Grafana, OpenTelemetry |

## Architecture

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

The reasons behind it, the ledger, events, Redis and the code layout are in [ARCHITECTURE.md](ARCHITECTURE.md).

### Main tables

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

### Events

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

Events are saved with the change they describe and published afterwards, so payments never wait for Kafka.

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
    PENDING --> ON_HOLD: the fraud check holds it
    ON_HOLD --> PENDING: confirmed, approved, or the hold ended
    ON_HOLD --> CANCELLED: cancelled, rejected, or not confirmed in time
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
| `ON_HOLD` | Security check | Reserved, not yet sent to the bank. The payee sees an ordinary pending payment. |
| `COMPLETED` | Completed | With the receiver |
| `FAILED` | Failed | Saved in the same commit as `REVERSED`, so money is never left held under it |
| `REVERSED` | Returned | Back with the sender |
| `CANCELLED` | Cancelled | Back with the sender: the payment was stuck before it reached the bank, or a held payment was cancelled or rejected |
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

## Fraud scoring

Every outgoing payment is scored from 0 to 100 after its money is reserved and before the bank sees it.

```mermaid
flowchart LR
    R["PENDING<br/>money reserved"] --> F["20 features from the<br/>payer's history so far"]
    F --> X["XGBoost<br/>calibrated probability"]
    F --> I["Isolation Forest<br/>anomaly percentile"]
    R --> U["Rules<br/>large amount, many payments a minute"]
    X & I & U --> S["Score 0 to 100"]
    S -- "low 0 to 30" --> A["approve: on to the bank"]
    S -- "medium 31 to 60" --> V["verify: the payer confirms with their PIN"]
    S -- "high 61 to 80" --> H["hold: goes through after 30 minutes<br/>unless the payer cancels"]
    S -- "critical 81 to 100" --> W["review: a fraud analyst decides"]
```

- **Score** = 100 × (0.9 × the model's calibrated probability + 0.1 × how far the payment sits in the
  top tenth of anomalies), plus 40 points for each rule it trips, capped at 100. The bands and what each
  does are settings (`FRAUD_BAND_*`, `FRAUD_ACTION_*`).
- **A held payment** is `ON_HOLD`: still reserved, not sent. Confirming, approving or the end of a timed
  hold sends it on; cancelling, rejecting or not confirming in time (10 minutes) cancels it and releases
  the money. An analyst has 24 hours before an unreviewed payment is cancelled. The payee sees an
  ordinary pending payment and never the score.
- **Without the model** (missing, failing to load, or `FRAUD_MODEL_ENABLED=false`), the rules alone score
  payments and each assessment records that it was made in rules-only mode.
- **Explanations:** SHAP values for the model's part, the rules that fired and the anomaly percentile,
  written as sentences ("First payment to this payee", "The payee's account is 2 days old"). The analyst
  page shows the probability and the anomaly percentile separately, and says that the percentile is not
  a probability.

**Training data is synthetic.** `python -m app.ml.dataset` simulates 180 days of PayStream users from a
fixed seed, with three labelled fraud patterns (account takeover, rapid-fire gift card and gaming runs,
mule scams) and legitimate payments that look like them on purpose (big purchases, a first payment to a
new person, late nights, new phones, rent, group collections). Every feature is computed from the history
before each payment only, by the same code that scores live payments. `python -m app.ml.train` splits
by time (70% train, 15% validation, 15% test), fills gaps and encodes on training data only, oversamples
fraud in the training split only, tunes XGBoost on validation, calibrates it, trains the Isolation
Forest on normal payments, and saves a versioned bundle with its metrics under `ml/artifacts/fraud/`.

Measured on the test split (8,129 simulated payments, 100 of them fraud), the bundle in this repository:

| Scorer | ROC-AUC | PR-AUC | Precision | Recall | False positives |
|--------|---------|--------|-----------|--------|-----------------|
| XGBoost alone | 0.994 | 0.953 | 0.894 | 0.930 | 11 |
| Score, held at 31 and above | 0.993 | 0.944 | 0.740 | 0.940 | 33 |
| Score, 61 and above | | | 0.936 | 0.870 | 6 |
| Rules alone | | | 0.742 | 0.230 | 8 |

These numbers describe the simulated patterns only. They say nothing about real-world fraud. The full
evaluation is in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) and on the model card in Fraud
monitoring.

## Business payments (sandbox)

Anyone can open one business account, with its own wallet, under **My business**. It takes money through
payment links or its own site.

```mermaid
sequenceDiagram
    participant Shop as Shop's server
    participant PS as PayStream
    participant C as Customer
    Shop->>PS: POST /gateway/checkout_sessions (test key, Idempotency-Key)
    PS-->>Shop: checkout url
    Shop->>C: redirect
    C->>PS: signs in, confirms with their PIN
    PS->>PS: ordinary payment: fraud check, ledger, bank
    PS-->>C: Paid, or Not confirmed yet
    PS->>Shop: payment.completed (signed webhook, retried)
    Shop->>Shop: check signature, skip repeats, ship
```

- **An intent is paid once.** It moves from `requires_payment` to `processing` to `succeeded` (then perhaps
  `refunded`) in the same database transaction as the payment itself.
- **Test keys** look like `sk_test_...`, are shown once and stored as SHA-256. Rotating one keeps the old key
  working for 24 hours. There are no live keys, and nothing ever asks for a card number.
- **Webhooks** (`payment.completed`, `payment.failed`, `payment.refunded`, `fraud.detected`) carry
  `PayStream-Signature: t=<time>,v1=<HMAC-SHA256>` and an event ID. A failed delivery is retried after 30 s,
  2 min, 10 min, 30 min, 2 h and 6 h. Receivers refuse signatures older than 5 minutes and skip repeated IDs.
- **Webhook addresses are checked before every request:** `https` on port 443 or 8443, every resolved
  address public, the connection made to a checked address, no redirects, 8 seconds at most.
- **Refunds** return the full amount from the business wallet. **Settlements** move sales to the owner's wallet.

Working clients and webhook receivers, with no packages to install, are in [examples/python](examples/python)
and [examples/javascript](examples/javascript).

## Money insights

Payments are put in categories automatically. In order: your own choice for that payment, your rule for
that payee, a keyword in the note ("lunch", "uber", "rent"), then the payee (a shop's category, or
"Friends & family" for a person). You can change any payment's category, apply it to the payee's later
payments, and add your own categories. Your categories are yours: the other person never sees them. The Insights page shows a month at a
time: money in and out, spending by category, income against spending over six months, budgets with a
month-end forecast, regular payments (weekly, fortnightly or monthly) with the next expected date,
spending that is unusual for you, and your largest payments. A notification goes out once when a budget
reaches 80% and once at 100%.

## AI assistant

The assistant answers questions about your own account, such as "How much did I spend this month?",
"Why did my last payment fail?", "Compare my expenses for the last two months" or "Am I exceeding my
budget?". It is built with LangGraph:

```mermaid
flowchart LR
    Q["Question"] --> G{"guard"}
    G -- "move money, other people,<br/>instruction overrides, SQL" --> N["Fixed reply"]
    G --> C{"classify"}
    C --> T["transactions agent"] & A["analytics agent"] & F["fraud agent"] & B["budget agent"]
    T & A & F & B --> R["respond"]
    R --> V{"validate"}
    V -- "every figure is in the data" --> OK["The model's answer"]
    V -- "a figure isn't" --> D["An answer written from the data"]
```

- **Read-only tools only.** `get_wallet_balance`, `get_transaction_history`, `get_transaction_status`,
  `get_monthly_expenses`, `get_category_spending`, `compare_monthly_spending`, `get_largest_transactions`,
  `get_failed_transactions`, `get_budget_status`, `get_fraud_alerts`, `generate_spending_summary`. They
  read through the same services as the pages, for the signed-in person only, and take no account or
  user argument. None can move money. All sums are worked out by the tools in integer cents, not by the
  model.
- **Each agent may call only its own tools.** When the model asks for any other tool, or for one with
  bad arguments, the agent runs its fixed plan for the question instead.
- **Validation** checks every amount, payment reference and percentage in the model's answer against
  the tool results. An answer with a figure that isn't there is replaced by one written from the data.
  Text in payment notes never counts as data, so a note can't plant numbers in an answer.
- **Models.** Ollama by default (free, runs on your computer; `qwen2.5:3b` works on a laptop CPU), any
  server with an OpenAI-compatible API, or none: without a model, the assistant still answers the
  supported questions straight from the data and says so. The model picker lists what is available.
- **History.** Conversations are saved for their owner, who can delete them, and are never written to
  the logs. Answers stream in, with cards that show the figures and link to the payments.

## Administration and monitoring

Administrators see totals, the health of each part and what needs a look, and can suspend people and
businesses, reconcile payments, review fraud cases, verify the ledger and read the audit log. Suspending needs
a reason, is audited, signs the person out everywhere, and stops payments from and to them.

`/metrics` serves Prometheus metrics: request latency and errors by route, payments by status, fraud flags,
reconciliation and outbox backlogs, webhook deliveries, job failures, database and Redis health. It is open in
development; elsewhere it needs `METRICS_TOKEN`. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to send OpenTelemetry traces.
The `monitoring` Compose profile adds Prometheus with alert rules, a ready-made Grafana dashboard and Jaeger.

## Security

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
- Wrong PINs are counted under the account's row lock, so parallel guesses gain nothing.
- API keys are stored as SHA-256 and webhook secrets are derived, not stored. Validation errors never repeat
  what was sent.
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

**For the assistant's language model** (optional), install [Ollama](https://ollama.com/download) and
download the default model, about 2 GB:

```powershell
ollama pull qwen2.5:3b
```

The assistant finds it within 20 seconds; no restart needed. Without it, the assistant answers from your
data without a model.

**The fraud model** is already trained and saved in `ml/artifacts/fraud/`. To rebuild the synthetic data
and retrain it (about a minute):

```powershell
.venv\Scripts\python -m app.ml.dataset
```

```powershell
.venv\Scripts\python -m app.ml.train
```

Training writes a new version next to the old one and points `ml/artifacts/fraud/CURRENT` at it; the
server uses it from the next payment. `--quick` tries two settings instead of the full grid.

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
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://jaeger:4318"; docker compose --profile monitoring up --build
```

adds Prometheus (http://localhost:9090), Grafana (http://localhost:3000) and Jaeger (http://localhost:16686).

```powershell
$env:OLLAMA_BASE_URL = "http://ollama:11434"; docker compose --profile ollama up --build
```

runs the assistant's model in Docker, downloading about 2 GB once.

```powershell
docker compose --profile dev up web-dev
```

runs the Vite dev server with hot reload at http://localhost:5173, against the API container.

The image includes the trained fraud model. For the assistant, run Ollama on your computer as in
option 1; the containers reach it at `host.docker.internal:11434`.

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
| `analyst@demo.example.com` | `@ana-analyst` | fraud analyst: sees Fraud monitoring, not Operations |

The password for all of them is `paystream-demo-1` (change it with `DEMO_PASSWORD` before the first start),
and the transaction PIN is `1234`. The demo shop's wallet is `@cornercafe`.

The demo data includes 20 payments and a few saved beneficiaries. Most
completed; one was returned because the bank never got it. Two are held for the bank when the app first
starts: "Bike repair" ($25.63) settles about a minute later, and "Plants" ($40.64) waits out a bank outage
and is then returned. Reconciliation resolves both within about two minutes; to keep them held for a demo
of the Operations page, start the server with `RECONCILE_INTERVAL_SECONDS=0`. Every demo payment has its
ledger journals, so the ledger verifies as balanced from the start.

On first start the seed also sends nine payments through the live fraud check, so Fraud monitoring has
real scores: a coffee, a lunch, then seven $25.00 gift card purchases by Bob from a device he has never
used, at `@gifthub`, a demo shop. The model decides what happens to them; with the bundle in this
repository the last two are held (one for a timed hold, one for an analyst). Alice and Bob have budgets.

Carol owns a demo business, **Harbor Books (demo shop)** (`@harborbooks`), with two payment links and eight
sales: six paid, one refunded, one left unpaid. The sample data comes from `app/seed.py`, which adds only what
is missing. For a clean start, stop the app, delete `paystream.db` and start it again.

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
| `FRAUD_SCREENING_ENABLED` | `true` | Score payments before they reach the bank. `false` sends them straight on. |
| `FRAUD_MODEL_ENABLED` | `true` | Use the trained model. `false` scores with the rules alone. |
| `FRAUD_MODEL_DIR` | `ml/artifacts/fraud` | Where the model bundles are; `CURRENT` names the one in use |
| `FRAUD_BAND_MEDIUM`, `FRAUD_BAND_HIGH`, `FRAUD_BAND_CRITICAL` | `31`, `61`, `81` | Lowest score of each band |
| `FRAUD_ACTION_LOW` … `FRAUD_ACTION_CRITICAL` | `approve`, `verify`, `hold`, `review` | What each band does |
| `FRAUD_VERIFY_MINUTES`, `FRAUD_HOLD_MINUTES`, `FRAUD_REVIEW_HOURS` | `10`, `30`, `24` | Time to confirm, length of a timed hold, time for an analyst |
| `FRAUD_RULE_POINTS` | `40` | Points added for each rule a payment trips |
| `FRAUD_AMOUNT_THRESHOLD_CENTS` | `1000000` | The large-amount rule: payments of at least this ($10,000) |
| `FRAUD_VELOCITY_MAX`, `FRAUD_VELOCITY_WINDOW_SECONDS` | `5`, `60` | The velocity rule: more payments than this from one wallet in the window |
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai` (any OpenAI-compatible server) or `none` |
| `OLLAMA_BASE_URL`, `LLM_MODEL` | `http://localhost:11434`, `qwen2.5:3b` | Where Ollama runs, and the model chosen by default |
| `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODELS` | unset | An OpenAI-compatible server, its key, and the model names to offer (comma-separated) |
| `LLM_TIMEOUT_SECONDS` | `90` | Longest wait for a model's answer |
| `DEMO_TOPUP_MAX_CENTS` | `100000` | Largest single "Add demo funds" ($1,000) |
| `SEED_DEMO_DATA` | `true` | Development only: create the demo users and payments |
| `DEMO_PASSWORD` | `paystream-demo-1` | Development only: the demo users' password |
| `PUBLIC_URL` | `http://localhost:8000` | Start of checkout and payment-link addresses |
| `WEBHOOK_SIGNING_KEY` | a development key | Derives webhook secrets. Required outside development. |
| `WEBHOOK_LOCAL_HOSTS` | unset | Development only: `host:port` webhooks may reach although not public |
| `METRICS_TOKEN` | unset | Bearer token for `/metrics`; outside development, metrics are off without it |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | Where to send traces. Unset: tracing off |
| `TRANSFERS_REQUIRE_PIN` | `true` | Whether the 0.1 `POST /transfers` needs a PIN |
| `TEST_DATABASE_URL` | unset | Tests only: run the suite against this database |

To set one for a local run, assign it in the same PowerShell window before starting the server:

```powershell
$env:BANK_TIMEOUT_RATE = "1"
.venv\Scripts\uvicorn app.main:app --reload --no-access-log
```

`.env.example` lists the settings worth knowing, with notes. Never commit a `.env` file; `.gitignore`
excludes it.

## API

Interactive reference: http://localhost:8000/docs while the app runs. A guide with every endpoint, error codes,
PowerShell examples and webhook signatures is in [docs/API.md](docs/API.md).

## Running tests

The app doesn't need to be running. Redis is simulated with `fakeredis`, Kafka with librdkafka's mock
cluster, and the assistant's model with a scripted stand-in.

```powershell
.venv\Scripts\python -m pytest -q -n 4
```

```powershell
.venv\Scripts\ruff check .
```

```powershell
npm --prefix frontend run lint
```

```powershell
npm --prefix frontend test
```

The browser tests run the main journeys against the built web app and a temporary database, on port 8021
(use `chrome` instead of `msedge` if you prefer):

```powershell
$env:E2E_CHANNEL = "msedge"; $env:E2E_PYTHON = "$PWD\.venv\Scripts\python.exe"; npm --prefix frontend run e2e
```

GitHub Actions ([ci.yml](.github/workflows/ci.yml)) runs linting, all tests, the build, the Docker image build
and dependency audits. It never deploys. Results are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

Against Oracle, which is the only run that exercises real `SELECT ... FOR UPDATE` row locks:

```powershell
docker compose up -d oracle
$env:TEST_DATABASE_URL = "oracle+oracledb://paystream:paystream@localhost:1521/?service_name=FREEPDB1"
.venv\Scripts\python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL
```

The Oracle run drops and recreates the tables, which wipes the Docker app's data.

## Performance

Measured on 30 December 2026 on one Windows 11 laptop (12 logical CPUs, 8 GB of memory) with SQLite and one
server process: 20 simultaneous visitors for 40 seconds, browsing, reading history and paying. The load
generator ran on the same laptop. Fraud scoring, PIN checks and the ledger were on; rate limits were off.

| Request | Count | Per second | Average ms | P95 ms | P99 ms | Errors |
|---|---|---|---|---|---|---|
| GET /api/v1/insights | 61 | 1.5 | 827 | 1200 | 1367 | 0.00% |
| POST /api/v1/payments | 87 | 2.1 | 2500 | 9500 | 9600 | 0.00% |
| GET /api/v1/transactions | 472 | 11.5 | 156 | 340 | 530 | 0.00% |
| GET /api/v1/transactions (filtered) | 140 | 3.4 | 159 | 350 | 600 | 0.00% |
| GET /api/v1/wallet | 167 | 4.1 | 97 | 230 | 470 | 0.00% |
| GET /api/v1/wallet/history | 139 | 3.4 | 177 | 390 | 510 | 0.00% |
| GET /api/v1/wallet/summary | 192 | 4.7 | 126 | 350 | 530 | 0.00% |
| Aggregated | 1258 | 30.8 | 341 | 1600 | 3100 | 0.00% |

The ledger balanced afterwards. How to read this:

- **Payments are slow under this load.** SQLite allows one writer at a time and a payment makes several short
  commits. One payment on its own takes about 0.27 s, mostly PIN hashing and fraud scoring. Oracle locks rows
  instead, but was not measured.
- **The fraud check held every payment in this run**, because new accounts paying many strangers quickly looks
  like fraud. So these times cover reserving and scoring, not the bank step.
- The first run exposed a real problem: reads took SQLite's write lock too. Overall P95 was 9.7 s at 10.2
  requests a second. Reads no longer take that lock.

To repeat it on a temporary server and database:

```powershell
.venv\Scripts\python perf\run.py
```

## Known limitations

- A simulation and a portfolio project, not production-ready software. It has had no outside security review.
- Docker, Oracle, a real Kafka broker, Redis, Prometheus, Grafana and Jaeger were not run on the development
  machine, which has no Docker. Their configuration is written; `docker compose up --build` is untested there.
- The fraud model learned from synthetic data. Its metrics say nothing about real fraud.
- Idempotency keys for payments are unique across all users, so two people who pick the same key collide:
  the second gets a `409`. Nothing about the first payment is revealed. Random keys avoid it.
- Refunds are for the full amount. No payment requests, scheduled payments, password reset or email verification.
- `pip-audit` reports CVE-2026-137940 in Pillow, which has no fixed release. It needs a crafted image opened with
  ImageMath; PayStream opens no images (Pillow comes with the PDF library). CI ignores that one advisory.
- The local model can be slow to start on a small laptop; the assistant then answers from the data without it.

## Future enhancements

Partial refunds, payment requests, scheduled payments, email verification and password reset, two-factor
sign-in, idempotency keys scoped to each user, and a measured run on Oracle.

## Contributors

- [Shreya Rajpoot](https://github.com/shreya255)
- [R0hithReddyG](https://github.com/R0hithReddyG)
