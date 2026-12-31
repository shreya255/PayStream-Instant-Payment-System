# Five-minute demo

Every name, balance and payment here is simulated.

**Before you start**

1. Follow "Option 1" in [README.md](README.md#setup). For clean data, stop the app, delete `paystream.db`, start it again.
2. If you use Ollama, ask the assistant one question first, so the model is loaded.
3. Open two browser windows, one of them private: Alice in the first, an administrator in the second.
   The demo accounts are in the README.

| Time | Show | Say |
|---|---|---|
| 0:00 | **Landing page and sign-in.** Open http://localhost:8000, tilt the card, sign in as Alice. | A simulated payment platform. Sessions are short, and passwords and PINs are hashed with Argon2. |
| 0:25 | **Dashboard.** Switch the balance range; open Money flow. | Every figure comes from the ledger, in whole cents. |
| 0:50 | **Send money.** Pay `@bob` $5.63 and confirm with the PIN. | Amounts ending in .63 make the bank answer late. The app says "awaiting bank", not "failed", and the money stays reserved. |
| 1:25 | **Transactions.** Open that payment's history. | Each status change is recorded with its reason. In about a minute reconciliation completes it. |
| 1:50 | **Fraud detection.** In the second window, open Fraud monitoring and a held case. | XGBoost, an Isolation Forest and rules give one score, with the reasons. It is trained on synthetic data. |
| 2:25 | **Assistant.** As Alice, ask "What is the status of my last payment?" | It can only read, only her data, and every figure is checked before it is shown. |
| 2:50 | **Insights.** Open the month, a budget and unusual spending. | Categories are automatic and can be corrected. |
| 3:10 | **Merchant checkout.** Sign in as Carol, open My business, Payment links, and copy one. Open it as Alice and pay. | The same payment engine: an intent can be paid only once, and the shop gets a signed webhook. |
| 3:55 | **Admin.** Open Operations: Overview, People, Ledger, then Audit log. | Suspending someone needs a reason and is audited. The Ledger tab recomputes every balance. |
| 4:30 | **Architecture.** Show the first diagram in [ARCHITECTURE.md](ARCHITECTURE.md). | The payment, its journal and its event commit together. Kafka can be down and payments still work. |

**If something differs**

- The new-payment steps may ask for a second confirmation: that is the fraud check. Confirm with the PIN.
- To keep a payment waiting on the bank longer, start the app with `RECONCILE_INTERVAL_SECONDS=0`, then
  settle it from Operations with "Check with bank".
