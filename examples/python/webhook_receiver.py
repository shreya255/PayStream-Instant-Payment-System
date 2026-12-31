"""A shop's webhook receiver, using only the Python standard library.

    set PAYSTREAM_WEBHOOK_SECRET=whsec_...      (PowerShell: $env:PAYSTREAM_WEBHOOK_SECRET="...")
    python examples/python/webhook_receiver.py

It listens on http://localhost:9000/webhooks. For PayStream to reach it, start PayStream
with WEBHOOK_LOCAL_HOSTS=localhost:9000 (development only).
"""

import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.environ.get("PAYSTREAM_WEBHOOK_SECRET", "")
MAX_AGE_SECONDS = 300
MAX_BODY_BYTES = 100_000
handled: set[str] = set()  # a real shop keeps this in its database


def is_genuine(secret: str, body: bytes, header: str) -> bool:
    """Checks the signature over the exact bytes received, and that it is recent."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        sent_at = int(parts["t"])
        given = parts["v1"]
    except (ValueError, KeyError):
        return False
    if abs(time.time() - sent_at) > MAX_AGE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), f"{sent_at}.".encode() + body, hashlib.sha256)
    return hmac.compare_digest(expected.hexdigest().encode(), given.encode())


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY_BYTES:
            return self.reply(413)
        body = self.rfile.read(length)
        if not is_genuine(SECRET, body, self.headers.get("PayStream-Signature", "")):
            print("Refused: bad signature")
            return self.reply(400)
        event = json.loads(body)
        if event["id"] in handled:  # PayStream may send an event more than once
            print("Already handled", event["id"])
            return self.reply(200)
        handled.add(event["id"])
        print(event["type"], json.dumps(event["data"]))
        # Ship the order on payment.completed, undo it on payment.refunded ...
        self.reply(200)

    def reply(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    if not SECRET:
        raise SystemExit("Set PAYSTREAM_WEBHOOK_SECRET first (Developers page, Show secret).")
    print("Listening on http://localhost:9000/webhooks")
    HTTPServer(("localhost", 9000), Handler).serve_forever()
