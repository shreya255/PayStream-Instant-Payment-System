// Creates a checkout and prints the page to send a customer to. Node.js 20+, no packages.
//
//   $env:PAYSTREAM_KEY = "sk_test_..."            (PowerShell; from the Developers page)
//   node examples/javascript/create-checkout.mjs 1250 "Two coffees" order-1001

const BASE = process.env.PAYSTREAM_URL ?? "http://localhost:8000";

export async function call(method, path, body, idempotencyKey) {
  const response = await fetch(`${BASE}/api/v1/gateway${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${process.env.PAYSTREAM_KEY}`,
      "Content-Type": "application/json",
      ...(idempotencyKey && { "Idempotency-Key": idempotencyKey }),
    },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(15_000),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(`${result.error.message} (request ${result.error.request_id})`);
  return result;
}

const [cents, description, order] = process.argv.slice(2);
if (!process.env.PAYSTREAM_KEY || !/^\d+$/.test(cents ?? "") || !description || !order) {
  console.error('Set PAYSTREAM_KEY, then: node create-checkout.mjs <cents> "<description>" <order number>');
  process.exit(1);
}
// The order number is the idempotency key, so a retry can't create a second payment.
const session = await call("POST", "/checkout_sessions", { amount_cents: Number(cents), description, order_ref: order }, order);
console.log("Send the customer to:", session.url);
const intent = await call("GET", `/payment_intents/${session.payment_intent}`);
console.log("Payment intent:", intent.id, intent.status);
