# PayStream API

## Using the API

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
| Wallet | `GET /api/v1/wallet`, `GET /api/v1/wallet/summary`, `/history?range=1d\|1w\|1m\|3m\|1y`, `/activity`, `/health`, `POST /api/v1/wallet/top-up` |
| Savings goals | `GET` and `POST /api/v1/goals`, `DELETE /api/v1/goals/{id}` |
| Payments | `GET /api/v1/recipients/{handle}`, `POST /api/v1/payments` |
| Transactions | `GET /api/v1/transactions` (filters, sorting, pages), `/export.csv`, `/{id}`, `/{id}/timeline`, `/{id}/receipt.pdf`, `POST /{id}/refund` |
| Beneficiaries | `GET` and `POST /api/v1/beneficiaries`, `PATCH` and `DELETE /api/v1/beneficiaries/{id}`, `GET /api/v1/payees/recent` |
| Held payments | `POST /api/v1/transactions/{id}/confirm` (with the PIN), `POST /api/v1/transactions/{id}/cancel` |
| Insights | `GET /api/v1/insights?month=YYYY-MM`, `GET` and `POST /api/v1/categories`, `DELETE /api/v1/categories/{name}`, `GET` and `PUT /api/v1/transactions/{id}/category`, `GET` and `PUT /api/v1/budgets`, `DELETE /api/v1/budgets/{id}` |
| Assistant | `GET /api/v1/assistant/models`, `GET /api/v1/assistant/conversations`, `GET` and `DELETE /conversations/{id}`, `POST /api/v1/assistant/chat` (Server-Sent Events) |
| Fraud monitoring (admins and fraud analysts) | `GET /api/v1/fraud/overview`, `/alerts`, `/transactions/{id}`, `POST /transactions/{id}/decision`, `GET /reviews`, `/model` |
| Notifications | `GET /api/v1/notifications` (pages, unread only), `/unread-count`, `PATCH /{id}`, `POST /read-all`, `POST /ws-ticket`, WebSocket `/ws?ticket=` |
| Administration | `GET /api/v1/admin/review`, `/reconciliation`, `/transactions/{id}` (journals, checks, bank record), `POST /transactions/{id}/reconcile`, `POST /transactions/{id}/resolve`, `GET /ledger/verify`, `/dead-letters`, `POST /dead-letters/{id}/retry`, `GET /audit`, `/system` |
| Business | `GET`, `POST` and `PATCH /api/v1/merchant`, and under it `/keys` (`/{id}/rotate`), `/links`, `/payments` (`/{id}/refund`), `/intents`, `/figures`, `/settlements`, `/webhooks` (`/{id}/secret`, `/{id}/test`), `/events`, `/deliveries/{id}/resend`, `/api-errors` |
| Gateway (test key) | `POST` and `GET /api/v1/gateway/payment_intents`, `GET /{id}`, `POST /{id}/cancel`, `POST /checkout_sessions`, `GET /checkout_sessions/{id}`, `POST /refunds` |
| Checkout | `GET /api/v1/checkout/{id}`, `POST /checkout/{id}/pay` (with the PIN), `GET /api/v1/payment-links/{id}`, `POST /payment-links/{id}/checkout` |
| People and businesses (admins) | `GET /api/v1/admin/overview`, `/users`, `/merchants`, `POST /users/{id}/suspend`, `/reinstate`, `POST /merchants/{id}/suspend`, `/reinstate` |
| Monitoring | `GET /metrics` |
| Health | `GET /health/live` (the process is up), `GET /health/ready` (database, Redis, event bus and outbox backlog; `503` when the database or Redis is down) |

`POST /api/v1/payments` and `POST /api/v1/wallet/top-up` need an `Idempotency-Key` header of 1 to 64
characters.

| Status | Cause |
|--------|-------|
| `401` | Not signed in, or the access token expired (refresh it) |
| `403` | Wrong PIN, or an admin or fraud monitoring endpoint called without that role |
| `404` | No such handle, or a transaction that isn't yours |
| `409` | No PIN set yet, a duplicate email, handle or beneficiary, an `Idempotency-Key` reused for a different payment, a payment already refunded, or a payment not waiting on the bank |
| `422` | Invalid input, insufficient balance (also for a refund the receiver has already spent), or paying yourself |
| `429` | Rate limit reached, or too many wrong passwords or PINs. `Retry-After` says how many seconds to wait. |

**The 0.1 API** (`POST /transfers`, `GET /transfers/{id}`, `GET /accounts...`, `GET /fraud/flagged`) still
works for existing clients, with the same request and response shapes, but now needs the same
`Authorization` header, and `POST /transfers` needs your PIN in `X-Transaction-Pin` (set
`TRANSFERS_REQUIRE_PIN=false` for old clients). Users can only send from, and read, their own wallet. Listing all accounts and the
fraud list are for admins.

## Taking a payment from your own site

Create a test key on the Developers page. Amounts are whole cents.

```powershell
$shop = @{ Authorization = "Bearer $env:PAYSTREAM_KEY"; "Idempotency-Key" = "order-1001" }
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/gateway/checkout_sessions -Headers $shop -ContentType "application/json" -Body '{"amount_cents":1250,"description":"Two coffees","order_ref":"1001"}'
```

Send the customer to the `url` in the reply. Ship when `payment.completed` arrives, not when the customer
returns: a payment can still be waiting on the bank. A webhook body looks like this:

```json
{"id": "evt_...", "type": "payment.completed", "created": "2026-12-30T14:00:00Z", "livemode": false,
 "data": {"payment_intent": "pi_test_...", "amount_cents": 1250, "currency": "USD", "order_ref": "1001", "status": "succeeded"}}
```

The signature is the HMAC-SHA256 of `<t>.<raw body>` with the endpoint's `whsec_...` secret. Complete receivers
are in `examples/`. To receive webhooks on your own computer, start PayStream with
`WEBHOOK_LOCAL_HOSTS=localhost:9000` (development only).
