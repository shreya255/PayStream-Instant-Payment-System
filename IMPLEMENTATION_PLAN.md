# PayStream AI: implementation plan

The upgrade runs over four days. This file records what each day delivered, what changed, how it was
tested and what is left, so work can resume in a new session.

**Current state:** Day 1 is complete and verified locally (details below). Nothing is committed yet: all
Day 1 work is uncommitted on the branch `day1-auth-wallet-ui`. Day 2 has not started.

## Day 1: what was delivered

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

## Files

### Backend: modified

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

### Backend: new

| File | Purpose |
|------|---------|
| `app/api/v1.py` | All `/api/v1` endpoints |
| `app/api/deps.py` | Signed-in user, wallet and admin dependencies |
| `app/services/auth.py` | Hashing, lockouts, access and refresh tokens |
| `app/services/users.py` | Registration and handles |
| `app/services/history.py` | Transaction views, dashboard summary, filters, CSV, PDF receipts |
| `app/migrations.py` | Runs Alembic on startup and adopts 0.1 databases |
| `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako` | Alembic setup |
| `alembic/versions/0001_baseline.py`, `0002_users_and_wallet_features.py` | The 0.1 schema, and Day 1's additions |

### Web app: new (`frontend/`)

- Setup: `package.json`, `package-lock.json`, `vite.config.ts`, `tsconfig*.json`, `index.html`,
  `public/theme-init.js`, `public/favicon.svg`, `.gitignore`
- `src/main.tsx`, `src/App.tsx`, `src/index.css`
- Pages (`src/pages/`): `Landing`, `Auth` (sign-in and registration), `Dashboard`, `Send`, `Receive`,
  `Scan`, `Transactions`, `TransactionDetail`, `Beneficiaries`, `Settings`, `Admin`, `NotFound`
- Components (`src/components/`): `AppShell`, `Charts`, `Logo`, `SettlementTrack`, `States`, `Status`,
  `TopUpDialog`, `TxnRow`, and `ui/` (`button`, `dialog`, `field`, `menu`, `misc`)
- Library (`src/lib/`): `api`, `auth`, `queries`, `theme`, `money`, `paylink`, `format`, `types`, `utils`,
  with tests `money.test.ts` and `paylink.test.ts`

### Tests

- Modified: `tests/conftest.py`, `tests/test_settlement.py`, `tests/test_fraud.py`, `tests/test_web.py`
- New: `tests/test_auth.py`, `tests/test_payments.py`, `tests/test_migrations.py`

## Database changes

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

## Test results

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

## Known issues

- **Oracle and Docker are untested.** The migration was written for Oracle (identity columns, foreign
  keys) and CI has an Oracle job, but neither ran here.
- **Camera scanning was not tried with a real camera.** The browser used for checks has none; decoding
  from an uploaded image was tested.
- **The simulated bank forgets on restart.** Its records are in memory, so after a restart it answers
  "never got it" for everything, and held payments are refunded at the next check.
- **Two tabs refreshing at the same moment** can look like refresh-token reuse, which signs out that
  sign-in in both tabs.
- **No password reset or email verification yet**, and notification preferences are saved but no
  notifications are sent.
- **Lockouts are per account only.** There is no per-address rate limiting until Redis arrives.
- **Charts group by UTC date**, so a payment just after local midnight east of UTC counts toward the
  previous day.
- **PDF receipts use a Latin-1 font**, so characters outside it are replaced.
- **Without `JWT_SECRET`, a development server restart signs everyone out** (a new random secret each run).
- **The demo shop page loads its font from Google Fonts** (as before); offline it falls back to a system
  font.
- The dashboard doesn't refresh by itself when the background job settles a held payment; it updates on
  the next visit or window focus.

## Remaining Day 1 tasks

- Run the Oracle test job and build the Docker image on a machine with Docker.
- Try camera scanning on a phone.
- Review and commit the Day 1 work.

## Planned: Days 2 to 4

A proposal based on the full specification, to be confirmed at the start of each day.

**Day 2: payment engine and account security**
- Double-entry ledger: immutable, balanced entries for every movement, available and reserved balances,
  settlement accounts, reconciliation reports, compensating entries for reversals.
- The full state machine (`INITIATED` to `PARTIALLY_REFUNDED`) with a state history table.
- Refunds and partial refunds, cancellation, payment requests, payment links, scheduled and recurring
  payments, transaction limits.
- Email verification, password reset, optional TOTP two-factor sign-in, session and device management,
  audit log.
- Redis: rate limiting, short-lived tokens; Mailpit for local email.

**Day 3: fraud models, money insights and merchants**
- Fraud pipeline: synthetic, clearly labelled training data; leakage-safe features; Isolation Forest and
  XGBoost with the rules as a fallback; a 0 to 100 risk score with configurable actions; SHAP
  explanations; fraud monitoring dashboard with review actions. Metrics reported only as measured.
- Expense categories, budgets and alerts, savings goals, subscription detection, spending analytics.
- Merchant sandbox: registration, test API keys, payment intents, checkout sessions, hosted checkout,
  signed webhooks with retries and logs, merchant dashboard, integration samples.

**Day 4: AI assistant, events and operations**
- LangGraph financial assistant on Ollama (optional OpenAI-compatible API) with read-only, user-scoped
  tools, deterministic arithmetic, streaming, history and prompt-injection defences.
- Kafka with a transactional outbox, idempotent consumers and dead-letter queues; Celery workers;
  WebSocket notifications.
- Prometheus, Grafana and OpenTelemetry; health and readiness checks; Locust load tests with measured
  results.
- Docker Compose profiles, GitHub Actions, architecture and sequence diagrams, screenshots.
