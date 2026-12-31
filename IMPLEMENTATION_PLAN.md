# PayStream AI: implementation plan

This file records what has been built, what changed, how it was tested and what is left, so work can
resume in a new session.

**Current state:** sign-in and the wallet app, the ledger with reliable payment processing, and fraud
scoring with money insights and the AI assistant, the redesigned web app, and business payments with
administration and monitoring are complete. What was not run is listed below.

## Business payments, administration and monitoring

### Completed features

| Area | Delivered |
|------|-----------|
| Business payments | Registration, profile, test API keys with rotation, payment links, intents, checkout sessions, hosted checkout, payment history, sales figures, full refunds, settlements |
| Webhooks | Signed events, retries, delivery log, resend, replay protection, checks against internal addresses |
| Developer pages | Keys, examples, webhooks, events, failed requests; Python and JavaScript samples |
| Administration | Overview, people, businesses, suspension; every action authorised and audited |
| Monitoring | Prometheus metrics, OpenTelemetry tracing, alert rules, Grafana dashboard, `monitoring` Compose profile |
| Delivery | GitHub Actions (no deployment), Playwright, ESLint, Locust, demo business in the seed data |

Database: migration `0006_merchants` adds the business, key, intent, checkout, webhook and API error tables,
suspension columns on `users`, and `payment_intent_id` on `transactions`.

### Test results

Measured on 30 December 2026, Windows 11, Python 3.13, Node.js 22, SQLite.

| Check | Result |
|---|---|
| Backend tests | 247 passed |
| Web app unit tests | 41 passed |
| Browser tests (Playwright, Edge) | 4 passed: the full journey, an uncertain payment reconciled, a payment link paid, a suspension |
| Ruff, ESLint, type check, production build | Clean |
| Example integrations | Python and JavaScript clients and receivers run against a real server; both webhooks verified |
| New pages at 1440 and 390 px | No console errors, no sideways overflow |
| `npm audit` | 0 vulnerabilities |
| `pip-audit` | 1: CVE-2026-137940 in Pillow, no fix available, code path not used |

The model was not retrained; its metrics are under "Evaluation" below.

### Performance

20 visitors for 40 seconds; conditions and caveats are in the README.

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

Before the fix described below: 10.2 requests a second overall, P95 9.7 s; payments 2.6 a second.

### Problems found and fixed

- On SQLite every request took the write lock, even reads. Reads now use a snapshot.
- PIN hashing and fraud scoring held that lock. They no longer do.
- On Oracle, parallel wrong PINs could have been under-counted. The counter is now read under a row lock.
- The 0.1 `POST /transfers` needed no PIN and had no rate limit. It now has both.
- Validation errors repeated what was sent, which could include a PIN.
- A suspended person's open live connection stayed open. It is now closed.
- Webhooks tried only the first address of a host, so one with an unreachable IPv6 address never got any.

### Not done or not verified

- **Docker is not installed here.** The images, Compose file, Oracle, a real Kafka broker and Redis, Prometheus,
  Grafana, Jaeger and the GitHub Actions workflow were written but never run. Only their YAML was parsed.
- Payment idempotency keys are unique across all users rather than per user.
- Refunds are full only.
- In the load test the fraud check held every payment, so the bank step was not measured under load.

### Setup

See "Setup" in [README.md](README.md).

## Web app redesign

A dark, black-and-orange design, custom built. Decisions and reasons are in
[docs/redesign.md](docs/redesign.md). Payments, fraud scoring, the assistant and the existing API
contracts are unchanged.

### Completed features

| Area | Delivered |
|------|-----------|
| Design system | Colour tokens, Space Grotesk and Inter (self-hosted), raised surfaces lit by the cursor, ambient light, spring motion, shimmer loading states. Dark only: the theme choice is gone |
| Landing page | An interactive 3D card with a payment network, a pinned horizontal showcase, an explorable payment path |
| Navigation | Collapsible sidebar with expandable groups, a sliding active marker, page transitions, a command palette (Ctrl+K) |
| Dashboard | Three views that rearrange shared tiles: metallic wallet card (tilt, flip, hide balance), balance history by range, what stands out, spending donut, health score, savings goals, security checks, activity heatmap, money flow, live feed |
| Assistant | An orb whose states follow the server's event stream, the steps it really took, animated figures, follow-up questions, a stop button |
| Payments | Six steps with the PIN inline and a processing screen while the request is open. The result shows only once the server answers, drawn as sent, waiting or returned |
| Fraud monitoring | A radar and a feed of real alerts (only new ones animate), a gauge for the riskiest held payment, contribution bars for each reason |
| Other pages | Expandable transaction rows, money flow on Insights, a sign-up card that fills in as you type, recoloured receive, scan and demo shop pages |

### Backend additions

- `GET /api/v1/wallet/history`, `/wallet/activity`, `/wallet/health`; `GET` and `POST /api/v1/goals`,
  `DELETE /api/v1/goals/{id}`.
- Migration `0005_savings_goals`: the `savings_goals` table.

### Test results

- Backend: 174 passed (SQLite). Web app: 41 passed; type check and production build clean. Ruff clean.
- In a browser at 1440 px, against the running API: landing, sign-in, dashboard, command palette,
  a $1.50 payment from start to receipt, assistant answers, transactions, Insights, fraud monitoring and a case.
- At 375 px: the landing page and every main signed-in page checked for sideways overflow. The landing page and fraud
  monitoring had some; fixed.

### Bugs found and fixed

- Pages crashed after sign-in in newer Chromium versions, where `window.scrollTo` returns a promise that
  an effect was passing back to React.
- The command palette hid payments found by the server, and said nothing matched above the results.
- The landing page crashed if a mouse was connected or removed while it was open (a hook called conditionally).
- The activity heatmap drew the current, unfinished week as oversized squares.

### Known limitations

- Frame rate was not measured: the browser available for checks throttles its pages.
- The reduced-motion versions were written but not checked in a browser.
- **The local model starts slowly here.** On this laptop (8 GB of memory) `qwen2.5:3b` took 2 min 40 s for its
  first reply after a cold start, longer than `LLM_TIMEOUT_SECONDS` (90), so the assistant fell back to an
  answer written from the data and said so. Once loaded, it answered a spending question in 6.3 s, and
  the figures passed validation.
- One question was tried with the real model; tool choice and longer conversations need more trials.

## Fraud scoring, money insights and the AI assistant

The goal was to make PayStream AI-assisted without weakening the payment engine. In priority order: a
working fraud pipeline and a reliable, read-only assistant first, then expense management. Everything
below runs against the real API and real data; no figure on any page is made up.

### Completed features

| Feature | Delivered |
|---------|-----------|
| Synthetic training data (`app/ml/dataset.py`) | A seeded simulation of PayStream users over 180 days, labelled `SYNTHETIC` in its file, its metadata and every page that shows its metrics. Three fraud patterns (account takeover, rapid-fire gift card and gaming runs, mule scams) and legitimate oddities that overlap with them on purpose (big purchases, large first payments to new payees, late nights, new phones, rent, group collections, friends paying someone who just joined, runs of game top-ups), so unusual is not the same as fraud |
| Leakage-safe features (`app/ml/features.py`) | 20 features computed by one function for training and for live payments, from the history before each payment only: amount, hour, night, payer and payee account age, new payee, new device, counts in the last hour, day and 30 days, time since the last payment, 90-day average and z-score, amount against balance, failed attempts in the last day, distinct payees, how many people paid this payee in a day, the category's share of past spending, and the payee's merchant category. A test rebuilds features with future rows removed and gets the same values |
| Training pipeline (`app/ml/train.py`) | Load and check columns; split by time (oldest 70% train, next 15% validation, newest 15% test); median imputation with missing-value flags and one-hot category, fitted on training only; fraud oversampled to 20% of the training split only; XGBoost tuned on validation PR-AUC over a small grid; isotonic calibration on validation; an Isolation Forest trained on normal training payments; the anomaly weight chosen on validation; one measurement on test; a versioned bundle (`ml/artifacts/fraud/<date>-<hash>/`, `CURRENT` names the live one) with metadata and metrics. `python -m app.ml.train` (or `--quick`) |
| Risk scoring (`app/services/risk.py`) | Every outgoing payment is scored after the money is reserved and before the bank sees it. Score 0 to 100 = 100 × (0.9 × calibrated probability + 0.1 × how far the payment sits in the top tenth of anomalies) + 40 points per rule hit, capped. Bands low 0–30, medium 31–60, high 61–80, critical 81–100, and the action for each band, are settings. The rules alone score payments when the model is missing, fails to load or raises, and the mode is recorded on each assessment. The ledger and state machine are unchanged: a held payment stays reserved |
| Held payments | New status `ON_HOLD` (from `PENDING`; to `PENDING` or `CANCELLED`). verify: the payer confirms with their PIN within 10 minutes, or it is cancelled. hold: it goes through after 30 minutes unless the payer cancels. review: an analyst approves or rejects within 24 hours, or it is cancelled. Cancelling releases the reservation with a `RELEASE` journal. A background job applies the deadlines. The payee sees an ordinary pending payment, no score and no hold steps |
| Explanations | SHAP values from `shap.TreeExplainer` for the model's part, the rules that fired, and the anomaly percentile, turned into plain sentences; model version and time stored with each assessment. The analyst page shows the calibrated probability, and labels the anomaly percentile as "how unusual, not a probability" |
| Fraud monitoring page (`/fraud`, admins and fraud analysts) | Payments scored, flagged, held now, decisions; score histogram; daily scored and flagged; the held, flagged and all-scored queues; a case view with reasons, features, status history, the payer's recent payments and the investigation history; approve or reject with a note; the model card with measured metrics, confusion matrix, SHAP importance and the band table. Every count comes from the database |
| Money insights (`app/services/insights.py`, `/insights`) | Automatic categories: the person's choice for the payment, their rule for the payee, a keyword in the note, then the payee (a shop's category, or "Friends & family"); custom categories; monthly and per-category budgets with a month-end forecast; budget alerts at 80% and 100%, once each per month; income against spending over six months; spending by category; recurring payments (weekly, fortnightly, monthly); unusual spending by category and by payment; the five largest payments |
| Assistant (`app/assistant/`, `/assistant`) | A LangGraph workflow: guard, intent classification, one of four agents (transactions, analytics, fraud, budget), response writing, response validation. 11 read-only tools. Ollama by default, any OpenAI-compatible server optionally, or no model at all. Streaming answers, saved conversations, data cards with links to the payments, a model picker |
| Web app | Insights, Assistant and Fraud monitoring pages; the "Security check" status with confirm and cancel on the payment and send pages; a category picker on each payment; a random device id per browser |

### LangGraph workflow

```mermaid
flowchart LR
    Q[Question] --> G{guard}
    G -- blocked --> E[Fixed reply]
    G --> C{classify}
    C -- help or unsupported --> E
    C --> T[transactions agent]
    C --> A[analytics agent]
    C --> F[fraud agent]
    C --> B[budget agent]
    T & A & F & B --> R[respond]
    R --> V{validate}
    V -- every figure found in the tool data --> OK[Model's answer]
    V -- an unsupported figure --> P[Answer written from the tool data]
```

- **guard** refuses, without calling a model or a tool: empty or over-long messages, requests to move
  money or change anything, questions about other people, attempts to override instructions or reveal
  them, and SQL.
- **classify** uses rules first (with the month, count, category and payment reference in the question)
  and asks the model only when the rules find nothing. A short follow-up keeps the previous topic.
- **agents** may only call their own tools (`AGENT_TOOLS`). The tool choice is the model's only when
  the model chose the topic; otherwise it is a fixed plan. A refused or malformed call falls back to the
  plan. Tools take no user or account argument: the `ToolBox` is built for the signed-in user.
- **respond** gives the model the tool results as data, never as instructions, and streams its tokens.
  With no model, or when the model fails, the answer is put together from the tools' own sentences.
- **validate** checks every amount, payment reference and percentage in the draft against the tool
  data, never against free text such as payment notes, and replaces a draft that fails.

Tools: `get_wallet_balance`, `get_transaction_history`, `get_transaction_status`,
`get_monthly_expenses`, `get_category_spending`, `compare_monthly_spending`, `get_largest_transactions`,
`get_failed_transactions`, `get_budget_status`, `get_fraud_alerts`, `generate_spending_summary`. All money
arithmetic is done by these tools in integer cents.

### Dataset

`ml/data/synthetic_payments.csv.gz`, generated from seed 20261229 (not committed; `python -m
app.ml.dataset` rebuilds it, and `metadata.json` holds its SHA-256). 54,191 payments, 1,334 labelled fraud
(2.46%): rapid-fire 588, mule scam 500, account takeover 246. Legitimate oddities: new friend 455, game
top-ups 322, big first payment to a new payee 267, group collection 220.

| Split | Payments | Fraud | Dates (simulated) |
|-------|----------|-------|-------------------|
| Train | 37,933 | 1,048 | Jan 1 to May 9 |
| Validation | 8,129 | 186 | May 9 to Jun 3 |
| Test | 8,129 | 100 | Jun 3 to Jun 29 |

### Model

Bundle `2026.12.29-6a1c11f7`: XGBoost (max depth 5, learning rate 0.1, 400 trees; best validation PR-AUC
0.9902 of the grid) with isotonic calibration (Brier 0.00227 raw, 0.00202 calibrated, on test); Isolation
Forest with 200 trees; weights 0.9 model, 0.1 anomaly (the validation search preferred 0.0; 0.1 is a
floor kept so a never-seen pattern still moves the score). Training took 50 seconds.

### Evaluation (measured, test split, synthetic data)

8,129 payments, 100 of them fraud. These numbers describe how well the model separates the simulated
patterns. They say nothing about real-world fraud, and 100 fraud cases is a small test set.

| Scorer | ROC-AUC | PR-AUC | Precision | Recall | F1 | False positives (rate) |
|--------|---------|--------|-----------|--------|----|------------------------|
| XGBoost at its threshold (0.429, best F1 on validation) | 0.9943 | 0.9529 | 0.894 | 0.930 | 0.912 | 11 (0.14%) |
| Combined score, held at 31 and above | 0.9930 | 0.9437 | 0.740 | 0.940 | 0.828 | 33 (0.41%) |
| Combined score, 61 and above | | | 0.936 | 0.870 | 0.902 | 6 (0.07%) |
| Rules alone (the fallback) | | | 0.742 | 0.230 | 0.351 | 8 (0.10%) |
| Isolation Forest alone | 0.9124 | 0.4635 | | | | |

Confusion matrix, combined score held at 31: 7,996 normal passed, 33 normal held, 6 fraud missed, 94
fraud held. By band: low 8,002 payments (6 fraud), medium 34 (7), high 1 (0), critical 92 (87). Largest
mean |SHAP|: new payee 2.14, time since the last payment 2.07, payee account age 2.03, payee category 1.86,
amount 1.42.

The seeded demo shows the live path: a burst of seven $25 gift card payments from a new device scores
4, 5, 8, 8, 11, then 62 (high: timed hold) and 92 (critical: analyst review), in `hybrid` mode.

### Database migration `0004_fraud_insights_assistant`

Additive. Applied to the local development database from `0003`, with its data kept (a copy was saved
first as `paystream.before-fraud-insights.db`).

| Change | Detail |
|--------|--------|
| `accounts.created_at`, `accounts.merchant_category` (new) | Account age for the model, backfilled from the owner's sign-up or first payment; the category of merchant accounts |
| `transactions` (new columns) | `device_id` (a keyed hash of the browser's id), `risk_score`, `risk_band`, `risk_action`, `hold_until`; index on status and hold deadline |
| `risk_assessments` (new) | One per scored payment: score, band, action, mode, model version, probability, anomaly percentile, rule hits, reasons, features |
| `fraud_reviews` (new) | The investigation history: holds, payer confirmations and cancellations, analyst decisions, deadlines |
| `categories`, `category_rules`, `transaction_categories`, `budgets` (new) | Custom categories; per-payee category rules; per-payment overrides; monthly budgets. A new device is one not seen in the payer's earlier payments |
| `chat_conversations`, `chat_messages` (new) | Assistant history, per user |

Payments made before the migration have no assessment; the check scores payments from then on.

### API endpoints

| Endpoint | Who | Purpose |
|----------|-----|---------|
| `POST /api/v1/transactions/{id}/confirm` | payer | Confirm a held payment with the PIN |
| `POST /api/v1/transactions/{id}/cancel` | payer | Cancel a held payment |
| `GET /api/v1/fraud/overview?days=` | analyst, admin | Counts, bands, actions, held now, decisions, histogram, daily trend |
| `GET /api/v1/fraud/alerts?state=held\|flagged\|all` | analyst, admin | The queues |
| `GET /api/v1/fraud/transactions/{id}` | analyst, admin | One case in full |
| `POST /api/v1/fraud/transactions/{id}/decision` | analyst, admin | Approve or reject, with a note; audited and rate limited |
| `GET /api/v1/fraud/reviews` | analyst, admin | Investigation history |
| `GET /api/v1/fraud/model` | analyst, admin | Model card: settings, data, metrics; or why no model is loaded |
| `GET /api/v1/insights?month=YYYY-MM` | user | The month's figures, series, budgets, recurring and unusual spending |
| `GET`, `POST /api/v1/categories`; `DELETE /api/v1/categories/{name}` | user | Categories |
| `GET`, `PUT /api/v1/transactions/{id}/category` | user | A payment's category, optionally for the payee from now on |
| `GET`, `PUT /api/v1/budgets`; `DELETE /api/v1/budgets/{id}` | user | Budgets |
| `GET /api/v1/assistant/models` | user | What can answer, and why not when nothing can |
| `GET /api/v1/assistant/conversations`; `GET`, `DELETE .../{id}` | user | Conversation history |
| `POST /api/v1/assistant/chat` | user | A question; Server-Sent Events: conversation, notice, status, tool, card, token, done, error |

### Security controls

- **Read-only by construction.** The assistant's tools only read through the same services the pages
  use. No tool takes a user or account id, and none can move money, so a convinced model still can't.
  A test compares balances before and after a conversation.
- **Isolation.** Tools, conversations, budgets, categories and alerts are scoped to the signed-in user;
  another user's payment reference, conversation or budget answers "not found" (404), never "forbidden".
- **Prompt injection.** The guard refuses override attempts before any model sees them; tool results
  reach the model as data; validation rejects any figure that isn't in the tool data, so text planted in
  a payment note can't put numbers in an answer (tested with such a note).
- **Model failures.** An unreachable or failing model gives a clear notice and an answer written from
  the data. An unknown model id is refused (422).
- **Fraud data.** Fraud pages and endpoints are for admins and fraud analysts; others get 403 and an
  audit entry. Payers never see scores; payees never see holds. Decisions are audited and rate limited.
- **Privacy.** The browser's device id is stored only as a keyed hash. Conversations are kept for their
  owner, who can delete them; they are not written to logs. The chat endpoint is rate limited.

### Test results

Measured on 2026-12-30 on Windows 11, Python 3.13, Node.js 22.14, SQLite.

| Check | Result |
|-------|--------|
| `pytest` (all backend tests) | 167 passed in 150 s |
| New: `test_risk.py` | 15 passed: bands and actions, the score formula, verify with PIN, payer cancel, payee privacy, deadlines, the timed hold, analyst approve and reject, staff-only access, overview counts, missing and broken model fall back to the rules, model inference, a burst from a new device scoring above café payments |
| New: `test_ml.py` | 8 passed: leakage guard, feature values, first payments, preprocessing with unknown categories and missing values, reproducible data, oversampling only in training, a small end-to-end training run, SHAP values matching `shap.TreeExplainer` |
| New: `test_insights.py` | 4 passed: month figures match the dashboard, custom categories and cross-user 404s, budgets with one alert per level and the daily forecast, recurring and unusual spending |
| New: `test_assistant.py` | 27 passed: tool scoping and figures, refused tools, guard cases, routing of the supported questions, follow-ups, all nine questions answered without a model, validation keeping true drafts and replacing invented amounts and note injections, model failure and unreachable Ollama, the Ollama check reused for 20 seconds, conversation privacy, balances unchanged |
| `ruff check`, `ruff format --check` | Clean |
| Web app: `tsc`, `vitest`, `vite build` | No type errors; 41 tests passed (new: streamed replies split across network chunks, the device id, held statuses); build succeeds |

Checked by hand in the browser, signed in as the demo users: Insights (charts, budgets, regular
payments, unusual spending, phone width); the assistant without a model (budget question, suspicious
payments, conversation list, phone width); Fraud monitoring as the analyst (tiles, charts, queue, the
critical case, model card); Bob's held payment with its cancel button; a regular user sent away from
`/fraud`.

This check found and fixed: the fraud page asked staff-only endpoints before redirecting a regular
user (two 403s and audit entries); conversation times without a time zone shown 5½ hours off; the
month-end forecast changing by the second, so Insights and the assistant could disagree by a cent; a
5-second wait on every question while Ollama wasn't running; the model loading on the first payment
instead of at startup; the budget line breaking into narrow columns; feature-importance bars squeezed by
long names; a long conversation title widening the list; "0 seconds after the previous payment"; the
"held now" note leaving out timed holds; the Docker image not including the trained model.

### Known limitations

- **The metrics are synthetic.** They measure the simulated patterns; the test set has 100 fraud cases.
- **Train and live data differ in one feature.** Live `failed_24h` doesn't count payments refused for
  insufficient funds before they were created; the simulation counts all failed attempts.
- **Hours and months are UTC** in features, insights and the assistant's dates.
- **A model's streamed draft shows before validation.** The checked answer replaces it when the reply
  ends, and the page marks a replaced draft.
- **Small local models can be slow on a CPU**, and the first answer waits for Ollama to load the model.
- **Docker with Ollama is untested here** (no Docker on this machine). Containers reach Ollama on the host
  through `host.docker.internal`.
- **No forecasting beyond a straight line** for budgets; spending forecasts were a stretch goal.

### Remaining tasks

- Try more questions with `qwen2.5:3b`; see the redesign section above for the first result.
- Run the Oracle test job and the Docker stack on a machine with Docker.

## Ledger and reliable payment processing

The goal was a fault-tolerant payment engine. In priority order: ledger correctness, the state
machine and reconciliation first, then the outbox, Kafka, Redis, workers and live notifications.
Everything below runs and is tested; nothing is a stub.

### Completed modules

| Module | Delivered |
|--------|-----------|
| Double-entry ledger (`app/services/ledger.py`) | AVAILABLE and RESERVED ledger accounts per wallet, CASH and SETTLEMENT system accounts; balanced journals (`RESERVE`, `SETTLE`, `RELEASE`, `REFUND_HOLD`, `REFUND`, `OPENING`) posted in the caller's transaction together with the ledger and wallet balances; unique journal references (`PS-00000042:SETTLE`) so a step can't post twice; compensating journals that point at the one they undo; immutable entries (ORM guard plus database triggers); `CHECK` constraints against negative balances; `verify()` that recomputes everything |
| State machine (`app/services/lifecycle.py`) | 11 states, an explicit transition table enforced by one function, a `transaction_events` history row for every change (reason, actor, request ID), the outbox topic for each state |
| Settlement and reconciliation (`settlement.py`, `bank.py`) | `PENDING`, `PROCESSING`, then the bank call; a timeout asks the bank before anything is released; `UNKNOWN` holds the money; a reconciliation pass with exponential backoff (30 s doubling to 1 h), a retry limit after which the payment needs review, a row lock and unique journals against double settlement, recovery of payments stuck in `PENDING` (cancelled) or `PROCESSING` (asked about); every check recorded in `reconciliation_attempts`; manual resolution by admins with evidence, where the bank's answer still wins |
| Simulated bank | Deterministic scenarios by amount: `.61` never received, `.62` reply lost, `.63` settles later, `.64` outage; records persisted in `sim_bank_payments` |
| Refunds (`refunds.py`) | The recipient of a completed payment refunds it with their PIN: `REFUND_PENDING` with a hold on their wallet, then `REFUNDED` with a compensating journal; refused if already refunded or the money is gone |
| Concurrency | The sender's wallet row locked for every payment; ledger and wallet balances updated in ascending id order, so concurrent journals queue instead of deadlocking; deadlocks and lock timeouts retried (`db.with_retries`); idempotency keys unchanged; tests with simultaneous payments and reconcilers |
| Transactional outbox and events (`app/events/`) | Seven topics with validated schemas (event ID, version, correlation ID); outbox rows written in the same commit as the change; a publisher with backoff and a parking limit; an in-process bus and a Kafka producer (idempotent, `acks=all`, keyed by payment); idempotent consumers (`processed_events`), retries, dead letters in a table and on `.dlq` topics; a Kafka consumer process |
| Redis (`app/infra/store.py`) | Rate limits, revoked sessions, single-use tickets, a summary cache invalidated on every money movement, job locks and status, pub/sub for live notifications; falls back to memory and reports it when Redis is down; never holds balances |
| Background jobs (`jobs.py`, `worker.py`) | Outbox publishing, reconciliation, dead-letter retries, notification email, maintenance; each idempotent and locked; run on threads in the API, or by Celery worker and beat in Docker, with retries and backoff |
| Live notifications (`notifications.py`, `realtime.py`, web app) | Notifications for payments sent, received, waiting on the bank, returned, refunded and flagged; history, unread count, read and unread; a WebSocket opened with a single-use ticket; toasts and automatic refreshes in the web app |
| Security | Per-action rate limits with `Retry-After`; logout and password changes end access tokens immediately; strict refresh-token reuse detection; an audit log of sign-in, profile, payment and admin activity without secrets; request IDs in responses, logs, audit entries, journals and events; settings checked on startup outside development |
| API | One error shape (`detail` plus `error.code`, `message`, `request_id`); `/health/live` and `/health/ready`; timeline, refund, notification and admin endpoints in Swagger |
| Web app | All 11 statuses; status history and refund on the payment page; notifications page and unread badge; live updates; the admin page became Operations, with reconciliation (counts, held payments, journals, checks, manual resolution), fraud flags, ledger verification, system and event status with dead-letter retry, and the audit log |
| Docker | Redis, Celery worker and beat in the default stack; `kafka` profile (KRaft broker and consumers), `mail` profile (Mailpit), `dev` profile (Vite with hot reload); non-root image; `.env.example` |

### Architecture changes

- **Still one deployable**, now with optional extra processes from the same image: Celery worker and
  beat, and a Kafka consumer. No new services with their own data; the database stays the only source of
  truth for money.
- **Money never waits for infrastructure.** Payments, the ledger and reconciliation read and write only
  the database. Kafka and Redis are best-effort around them: events wait in the outbox when the bus is
  down, and Redis features fall back to memory.
- **At-least-once, not exactly-once.** Every consumer is idempotent through `processed_events`, written in
  the same commit as its work, so database effects happen once. Side effects outside the database (an
  email) can repeat. Nothing here claims exactly-once processing.
- **Wallet balances are kept with the ledger.** `accounts.balance_cents` (available) and
  `accounts.reserved_cents` are updated in the same transaction as the ledger entries, so the 0.1 API and
  existing queries keep working, and `verify()` proves they agree with the entries.
- **The bank is never called inside a database transaction.** SQLite locks the whole database, and a slow
  bank call would block every payment; the code reads, calls the bank, then re-locks and re-checks before
  applying the answer.
- **Refresh grace period dropped.** An early draft let a just-rotated refresh token be reused for a few
  seconds, for tabs refreshing together. That weakens stolen-token detection, so it was removed in favour
  of a browser lock that makes tabs take turns.

### Database migration `0003_ledger_and_reliability`

Additive, and it carries existing data forward (tested on a database from before the ledger, with payments in every state).

| Change | Detail |
|--------|--------|
| `accounts.reserved_cents` (new) | Held money, `CHECK (reserved_cents >= 0)`; backfilled from held payments |
| `transactions` (new columns) | `reference` (unique, backfilled `PS-%08d`), `failure_reason`, `updated_at`, `correlation_id`, `reconcile_attempts`, `next_reconcile_at`, `needs_review`; index on status and next check. Existing `PENDING` rows that had reached the bank become `PROCESSING`. |
| `refresh_tokens.rotated_at` (new) | When the token was exchanged |
| `transaction_events` (new) | Status history; one backfilled row per existing payment |
| `ledger_accounts`, `journals`, `ledger_entries` (new) | The ledger; opening journals created from every existing wallet balance, so the ledger balances from the first moment. Entries and journals are append-only (triggers on SQLite and Oracle). |
| `reconciliation_attempts` (new) | Every check with the bank |
| `sim_bank_payments` (new) | The simulated bank's own records |
| `outbox_events`, `processed_events`, `dead_letters` (new) | Events, consumer idempotency, failed deliveries |
| `notifications` (new) | In-app notifications, unique per event, person and kind |
| `audit_logs` (new) | The audit trail |

### Kafka topics

`payment.initiated`, `payment.completed`, `payment.failed`, `payment.reversed`, `fraud.detected`,
`notification.requested`, `reconciliation.requested`, each with a `.dlq` companion. Messages are keyed by
payment, so one payment's events stay in order. Consumers: `notifier` (payment, fraud and reconciliation
events to notifications), `delivery` (email copies), `reconciliation-scheduler` (brings an `UNKNOWN`
payment's next check forward).

### Redis usage

Rate limits, revoked sessions and tokens, WebSocket tickets, the dashboard summary cache, job locks and
last-run status, and pub/sub for live notifications. All keys have TTLs. Redis never holds a balance.

### Test results

Measured on 2026-12-29 on Windows 11, Python 3.13, Node.js 22.14, SQLite.

| Check | Result |
|-------|--------|
| Backend tests (`pytest`) | 113 passed in 55.5 s (54 before the ledger work) |
| Lint (`ruff check`, `ruff format --check`) | Clean |
| Web app type check (`tsc -b`) | Clean |
| Web app unit tests (`vitest`) | 36 passed (28 before, plus payment statuses and live notifications) |
| Web app build (`vite build`) | Succeeds. The main script is 204 KB gzipped. |
| Kafka | Tested against librdkafka's built-in mock cluster, not a real broker |
| Redis | Tested with `fakeredis`, and the fallback with a Redis that doesn't answer; not a real server |
| Oracle, Docker image, Compose stack | Not run: Docker isn't installed on this machine |

New backend tests by area:

- **Ledger** (`test_ledger.py`): new wallets open balanced; a completed payment posts reserve then
  settle; a failed one is reversed with compensating entries; a journal posts once; unbalanced journals
  and negative balances are refused; ledger rows can't be changed or deleted; `verify()` catches a wallet
  edited behind the ledger's back; every API flow leaves the ledger balanced.
- **State machine and reconciliation** (`test_reconciliation.py`): the full transition table, rejected
  requests leave nothing, timelines, each bank scenario (`.61` to `.64`) with a controlled clock,
  backoff then needs review, concurrent reconcilers settling once, stuck payments, manual resolution
  (the bank wins; refused when not held; audited), ledger verification over the API, refunds (once
  only, PIN, not the payer, not after the money is spent), deadlock retry, grouped history filters.
- **Events** (`test_events.py`): outbox rows and correlation IDs, duplicate delivery processed once,
  retries then dead letter then admin retry, schema validation, Kafka unavailable (payments complete,
  events back off, then publish), parking after the attempt limit, a Kafka round trip with a duplicate.
- **Redis and jobs** (`test_store_and_jobs.py`): sign-in and payment rate limits, Redis failing over to
  memory with readiness reporting it, single-use tickets, locks, logout ending the access token, cache
  invalidation, payments ignoring cached balances, the reconcile job, job locks, maintenance, Celery
  retries, the in-process scheduler, health during a Kafka outage.
- **Notifications and security** (`test_notifications.py`, `test_security.py`): each outcome notifies the
  right people, history and read state, switched-off notifications not created, a fresh ticket for each
  socket, a live push only to the recipient; admin routes refused and audited, no secrets in audit
  entries or logs, sign-outs attributed to the person, request IDs, the error shape, notification
  routes need a session.
- **Migrations** (`test_migrations.py`): a database from before the ledger, with payments in every state upgrades with
  balanced ledger, correct holds and working triggers.

**Checked by hand in the browser**, on this machine's existing database (21 payments, created before
the ledger), which was backed up first:

- On start, the database upgraded to migration 0003 and the ledger balanced (10 opening journals).
- A $5.63 payment (the delayed-bank scenario) was held as "Waiting for the bank". The reconciler's first
  check found the bank still settling and the second completed it; the open page updated itself.
- Payments to Alice arrived live: the unread count rose without a reload and a "Money received" toast
  appeared.
- A refund with a wrong PIN was refused with the tries left and the dialog stayed open; the right PIN
  refunded it, and the status history shows both refund steps.
- Notifications: marking one read and marking all read both updated the badge.
- A $3.64 payment (the bank-outage scenario): the admin's "Check with bank" kept it held, and
  "Resolve" as not paid, with an evidence note, returned the money to Alice.
- Afterwards the ledger still balanced across 20 journals, all five jobs had run without failures, there
  were no failed deliveries, and the audit log listed every action with its request ID.
- Operations, Notifications and payment details at phone width and in dark mode.
- The browser console showed no errors other than the expected 403 from the wrong PIN.

This check found three problems, now fixed: sign-outs were audited as "Anonymous" (now the person,
with a test); the Operations page was wider than a phone screen (a wide table stretched it, and large
totals overflowed their tiles); and the payment track said "No answer" even when the bank had replied
that it was still settling (now "Not confirmed yet").

### Known limitations

- **Oracle, Docker, real Redis and real Kafka are untested here.** The migration has Oracle triggers and
  CI has an Oracle job, but neither ran on this machine.
- **The Kafka mock can't create topics**, so the test relies on auto-creation; the broker in Docker Compose
  creates topics on first use too.
- **Email copies of notifications** are only sent when `SMTP_HOST` is set, and an email can repeat if a
  consumer is retried after sending (at-least-once).
- **WebSocket tickets appear in the URL.** They are single-use and last 30 seconds, and uvicorn's access
  log is off in Docker and in the README's commands, but a proxy in front could still log them.
- **Demo data's ledger journals carry the seed time**, not the backdated payment dates.
- **Status history (`transaction_events`) is append-only in the ORM only**; ledger tables also have
  database triggers.
- **One main script of 204 KB gzipped**; Vite warns about chunk size. Pages are already split.
- **An admin who opens someone else's payment by its link sees it from the recipient's side** ("Payment
  received"). This is older behaviour; Operations' Details view shows such payments correctly.
- **No partial refunds, scheduled or recurring payments, or payment requests yet**; they are planned next.

### Remaining tasks

- Run the Oracle test job, build the Docker image and bring up the Compose stack (with and without the
  `kafka` profile) on a machine with Docker.

## Sign-in, wallet app and safe bank timeouts

Every item below works against the real API. No page, button or number is a placeholder.

| Area | Delivered |
|------|-----------|
| Landing page | PayStream AI branding, a hero with a live example payment (with a "make the bank time out" toggle), how it works, features, security, sign-in and registration links, responsive navigation, footer |
| Sign-in | Registration, sign-in, sign-out, JWT access tokens (15 minutes, kept in memory) with rotating refresh tokens in an `httpOnly` cookie, Argon2 password hashing, sign-in lockout, protected routes, user and admin roles, form validation on both sides |
| Profile and settings | Name, password change (signs out other sessions), transaction PIN (set and change, needs the password), theme (light, dark, match device; saved to the profile), notification preferences, sign-out |
| Dashboard | Balance (and money held for the bank), money in, money out, spending this month, completed and failed counts, money in and out by month, daily spending for 30 days, recent activity, quick actions (send, receive, scan and pay, add demo funds, transactions) |
| Send money | Recipient by handle, saved beneficiary or recent payee; amount and description; balance check; review; PIN; live status with the settlement track; receipt; save as beneficiary |
| Receive money | Handle, personal QR code, optional amount and note, copy handle, copy link, download QR, share |
| QR payments | Camera scanning and image upload, both decoding in the browser; only PayStream's own `/pay` links or bare handles are accepted; opens the review step prefilled |
| Transaction history | Reference, parties, amount, type, date and time, status, description; search; date, amount, status, direction and type filters (kept in the address); sorting; pages; CSV export; detail page; PDF receipts |
| Beneficiaries | Add, view, rename, remove, pay; recently paid people suggested, with a one-click save |
| Admin review | Payments waiting on the bank, with "Check with bank"; payments flagged by the fraud rules |
| Demo shop | `checkout.html` now hands the payment to PayStream's `/pay` link instead of calling the API itself |
| Demo data | Development-only seed: four users and an admin, all labelled "(demo)" at `demo.example.com`; 19 payments with completed, refunded and held outcomes; one flagged payment; four saved beneficiaries; balances that add up |

### Bugs found in the original code, and fixed

1. **A bank timeout refunded the sender without asking the bank.** After the last timed-out attempt,
   settlement marked the payment failed and gave the money back, even though the bank may have paid it and
   only the answer was lost (the code carried a comment saying so). That could pay the receiver and
   refund the sender. Now settlement asks the bank for the payment's status before any refund. If the
   bank can't be reached, the payment becomes `UNKNOWN` and the money stays held. A background job and an
   admin action ask again later, and refund only when the bank confirms it never got the payment.
2. **A crash mid-refund could leave money held for good.** `FAILED` and the refund were saved in two
   commits. A crash between them left the payment `FAILED` with the money held, and nothing ever looked at
   it again. A concurrent reader could also see the half-finished state. They are now one commit
   (regression test: `test_a_crash_during_the_refund_leaves_the_payment_for_the_next_check`).
3. **No authentication.** Anyone could send money from any account, list every account and balance, and
   read every transfer. All endpoints now need a signed-in user, return only that user's data, and keep
   account listings and the fraud list for admins.
4. **No migrations.** Tables were made with `create_all`, so schema changes could never reach an existing
   database. Alembic now manages the schema, and adopts an existing 0.1 database without losing data.
5. **Times without a time zone.** The API sent UTC times without saying so, so browsers read them as local
   time. The new API marks them as UTC. The 0.1 API keeps its original format for existing clients.

### Architectural decisions

- **One server, one origin.** FastAPI serves the built React app as well as the API. That keeps the
  refresh cookie `SameSite=Strict`, keeps the content security policy simple, and means local setup needs
  one process. Vite's dev server proxies `/api` for development.
- **A modular monolith.** No new services. The reconciliation job is a thread inside the API process; it
  moves to a worker when Celery arrives.
- **Money is integer cents everywhere**, including the browser, which parses and formats amounts without
  floating point.
- **Tokens:** the access token lives in memory only, so injected script can't read it from storage. The
  refresh token is an `httpOnly` cookie limited to `/api/v1/auth`, stored server-side only as a SHA-256
  hash, rotated on every use, with reuse detection that revokes the whole sign-in.
- **The bank's uncertainty is a state.** `UNKNOWN` sits in the state machine with explicit allowed
  transitions, and reconciliation locks the transaction row so two checks can't both credit or refund.
- **Idempotency in the web app:** the send flow keeps one `Idempotency-Key` while the payment details are
  unchanged, so a double click, a retry after a dropped connection, or a second PIN attempt can't pay
  twice.
- **The 0.1 API stays**, with the same shapes, behind the same sign-in.
- **UI components:** shadcn/ui's approach (Radix primitives, `class-variance-authority`, Tailwind,
  components kept in the repository under `frontend/src/components/ui`), written for this design system
  rather than generated with the shadcn CLI. Tailwind v4, TanStack Query, Recharts, Framer Motion, Lucide.
- **Design:** an original violet-ink palette, Bricolage Grotesque, and one signature element, the
  settlement track that shows where a payment's money is. Chart colours were checked for contrast and
  colour-blind separation in both themes.

### Files

#### Backend: modified

| File | Change |
|------|--------|
| `app/main.py` | Migrations on startup, demo seed in development, reconciliation thread, security headers, serves the web app |
| `app/config.py` | Sign-in, lockout, cookie, reconciliation and demo settings; `JWT_SECRET` required outside development |
| `app/models/__init__.py` | `User`, `Beneficiary`, `RefreshToken`; account handle, owner and kind; transaction description and kind; `UNKNOWN` status |
| `app/schemas/__init__.py` | Request and response models for the new API; UTC-marked times |
| `app/services/settlement.py` | Bank status checks, `UNKNOWN`, reconciliation, one-commit refunds |
| `app/services/transfers.py` | Descriptions, demo top-ups, clean rollback on errors |
| `app/api/routes.py` | The 0.1 endpoints, now behind sign-in and ownership checks |
| `app/seed.py` | System reserve and merchant handle; development-only demo users, payments and beneficiaries |
| `app/static/checkout.html` | Hands payment to PayStream's `/pay` link |
| `app/static/index.html` | Removed; replaced by the React app |
| `requirements.txt` | alembic, argon2-cffi, PyJWT, email-validator, fpdf2 |
| `Dockerfile`, `.dockerignore`, `docker-compose.yml` | Builds the web app into the image; passes `APP_ENV` and `JWT_SECRET` |
| `.gitlab-ci.yml` | A web job: type check, unit tests, build |
| `README.md` | Rewritten for the new features, setup and API |

#### Backend: new

| File | Purpose |
|------|---------|
| `app/api/v1.py` | All `/api/v1` endpoints |
| `app/api/deps.py` | Signed-in user, wallet and admin dependencies |
| `app/services/auth.py` | Hashing, lockouts, access and refresh tokens |
| `app/services/users.py` | Registration and handles |
| `app/services/history.py` | Transaction views, dashboard summary, filters, CSV, PDF receipts |
| `app/migrations.py` | Runs Alembic on startup and adopts 0.1 databases |
| `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako` | Alembic setup |
| `alembic/versions/0001_baseline.py`, `0002_users_and_wallet_features.py` | The 0.1 schema, and the sign-in and wallet additions |

#### Web app: new (`frontend/`)

- Setup: `package.json`, `package-lock.json`, `vite.config.ts`, `tsconfig*.json`, `index.html`,
  `public/theme-init.js`, `public/favicon.svg`, `.gitignore`
- `src/main.tsx`, `src/App.tsx`, `src/index.css`
- Pages (`src/pages/`): `Landing`, `Auth` (sign-in and registration), `Dashboard`, `Send`, `Receive`,
  `Scan`, `Transactions`, `TransactionDetail`, `Beneficiaries`, `Settings`, `Admin`, `NotFound`
- Components (`src/components/`): `AppShell`, `Charts`, `Logo`, `SettlementTrack`, `States`, `Status`,
  `TopUpDialog`, `TxnRow`, and `ui/` (`button`, `dialog`, `field`, `menu`, `misc`)
- Library (`src/lib/`): `api`, `auth`, `queries`, `theme`, `money`, `paylink`, `format`, `types`, `utils`,
  with tests `money.test.ts` and `paylink.test.ts`

#### Tests

- Modified: `tests/conftest.py`, `tests/test_settlement.py`, `tests/test_fraud.py`, `tests/test_web.py`
- New: `tests/test_auth.py`, `tests/test_payments.py`, `tests/test_migrations.py`

### Database changes

All in migration `0002_users_and_wallet_features`. It only adds; no existing column or row is changed or
removed, and a 0.1 database is upgraded in place (tested).

| Table | Change |
|-------|--------|
| `users` (new) | Email (unique), name, Argon2 password hash, role, PIN hash, PIN and sign-in failure counters and lock times, theme, three notification preferences, created time |
| `accounts` | New `user_id` (unique; foreign key except on SQLite, which can't add one to an existing table), `handle` (unique), `kind` (`PERSONAL`, `MERCHANT`, `SYSTEM`; existing rows become `PERSONAL`) |
| `transactions` | New `description` (up to 140 characters) and `kind` (`TRANSFER` or `TOP_UP`; existing rows become `TRANSFER`); new index on receiver and time. Status may now be `UNKNOWN`. |
| `beneficiaries` (new) | Who saved whom, nickname, created and last-paid times; unique per user and payee |
| `refresh_tokens` (new) | SHA-256 of each refresh token, its sign-in family, expiry and revocation time |

The `CHECK (balance_cents >= 0)` constraint and the unique idempotency key from 0.1 are unchanged. A test
compares the migrations with the models so they can't drift apart.

### Test results

Measured on 2026-12-21 on Windows 11, Python 3.13, Node.js 22.14, SQLite.

| Check | Result |
|-------|--------|
| Backend tests (`pytest`) | 54 passed. The original suite had 17. |
| Lint (`ruff check`, `ruff format --check`) | Clean |
| Web app type check (`tsc -b`) | Clean |
| Web app unit tests (`vitest`) | 28 passed (money parsing and formatting, QR and payment-link parsing) |
| Web app build (`vite build`) | Succeeds. The main script is 199 KB gzipped. |
| Oracle test run | Not run: Docker isn't installed on this machine |
| Docker image build | Not run, for the same reason |

The backend tests cover registration, sign-in, lockout, refresh rotation and reuse, expired and forged
tokens, profile, password and PIN changes; sending money, the same key twice, six simultaneous
submissions of one payment, insufficient balance, invalid and self recipients, wrong PIN countdown and
lock, no PIN set, the QR lookup-then-pay flow, the recipient's view, demo top-ups, cross-user isolation,
private beneficiaries, admin review and reconciliation, integer money columns; bank timeouts, status
checks, `UNKNOWN`, four simultaneous reconciliations, a crash mid-refund, illegal state changes; and
migrations of a 0.1 database and the demo data's consistency.

**Checked by hand in the browser** (the built app served by the API, at phone, tablet and desktop
widths, light and dark): landing page and its bank-timeout example; registration (including the server's
rejection of a reserved email domain), sign-in, sign-out from the menu and from Settings, protected pages
redirecting to sign-in; dashboard figures against the transaction list; a payment to `@bob` with a wrong
PIN (refused, "4 tries left") and then the right one; a QR payment from an uploaded image, and a QR code
for another website refused; transaction search and filters; transaction details; saving and listing
beneficiaries; adding demo funds; setting a PIN; theme and notification settings surviving a reload; the
admin queue and "Check with bank"; a non-admin opening the admin page; another user's transaction
showing as not found; the demo shop hand-off, including the insufficient-balance message. The README's
PowerShell API examples were run as written.

### Known issues (current status)

- **Oracle and Docker are untested.** The migration was written for Oracle (identity columns, foreign
  keys) and CI has an Oracle job, but neither ran here.
- **Camera scanning was not tried with a real camera.** The browser used for checks has none; decoding
  from an uploaded image was tested.
- ~~The simulated bank forgets on restart.~~ Fixed: its records are a table (`sim_bank_payments`).
- ~~Two tabs refreshing at the same moment can look like refresh-token reuse.~~ Fixed: tabs take
  turns through a browser lock (`navigator.locks`).
- **No password reset or email verification yet.** Notifications are now sent in the app; email
  copies go out only when `SMTP_HOST` is set.
- ~~Lockouts are per account only.~~ Fixed: per-action rate limits in Redis.
- **Charts group by UTC date**, so a payment just after local midnight east of UTC counts toward the
  previous day.
- **PDF receipts use a Latin-1 font**, so characters outside it are replaced.
- **Without `JWT_SECRET`, a development server restart signs everyone out** (a new random secret each run).
- **The demo shop page loads its font from Google Fonts** (as before); offline it falls back to a system
  font.
- ~~The dashboard doesn't refresh by itself when a held payment settles.~~ Fixed: live
  notifications refresh it.

### Remaining tasks

- Run the Oracle test job and build the Docker image on a machine with Docker.
- Try camera scanning on a phone.

## Planned next

- Run the Docker stack, the Oracle tests and the GitHub workflow.
- Idempotency keys scoped to each user; partial refunds.
- Payment requests, scheduled payments, transaction limits.
- Email verification, password reset, two-factor sign-in.
