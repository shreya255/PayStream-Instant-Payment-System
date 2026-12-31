"""Creates a checkout and prints the page to send a customer to. Standard library only.

$env:PAYSTREAM_KEY = "sk_test_..."            (PowerShell; from the Developers page)
python examples/python/create_checkout.py 12.50 "Two coffees" order-1001
"""

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("PAYSTREAM_URL", "http://localhost:8000")


class PayStreamError(Exception):
    pass


def call(method: str, path: str, body: dict | None = None, idempotency_key: str | None = None):
    headers = {
        "Authorization": f"Bearer {os.environ['PAYSTREAM_KEY']}",
        "Content-Type": "application/json",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"{BASE}/api/v1/gateway{path}", data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        error = json.load(exc)["error"]
        raise PayStreamError(f"{error['message']} (request {error['request_id']})") from exc


def to_cents(text: str) -> int:
    """Whole cents without floating point: 12.5 becomes 1250."""
    dollars, _, cents = text.partition(".")
    if not dollars.isdigit() or len(cents) > 2 or (cents and not cents.isdigit()):
        raise SystemExit("Give the amount like 12.50")
    return int(dollars) * 100 + int(cents.ljust(2, "0"))


def create_checkout(amount_cents: int, description: str, order: str) -> dict:
    # The order number is the idempotency key: a retry returns the same payment intent
    # instead of a second one, so the order can only be paid once.
    return call(
        "POST",
        "/checkout_sessions",
        {"amount_cents": amount_cents, "description": description, "order_ref": order},
        idempotency_key=order,
    )


if __name__ == "__main__":
    if "PAYSTREAM_KEY" not in os.environ or len(sys.argv) != 4:
        raise SystemExit(__doc__)
    session = create_checkout(to_cents(sys.argv[1]), sys.argv[2], sys.argv[3])
    print("Send the customer to:", session["url"])
    intent = call("GET", f"/payment_intents/{session['payment_intent']}")
    print("Payment intent:", intent["id"], intent["status"])
