"""Webhooks: signing, where they may go, retries, replays and what is sent."""

import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import select, update

from app.config import settings
from app.db import SessionLocal
from app.events.consumers import dispatch
from app.events.publisher import drain
from app.models import OutboxEvent, WebhookAttempt, WebhookDelivery, WebhookEvent, utcnow
from app.services import webhooks
from app.services.webhooks import UnsafeUrl, check_url, sign, verify_signature
from tests.conftest import PIN, headers_for
from tests.test_merchant import new_session, pay_session, shop  # noqa: F401  (fixture)

# --- signatures ---------------------------------------------------------------------


def test_signature_round_trip():
    body = b'{"id":"evt_1"}'
    header = sign("whsec_a", body, timestamp=1_000)
    assert verify_signature("whsec_a", body, header, now=1_010)
    assert not verify_signature("whsec_b", body, header, now=1_010)
    assert not verify_signature("whsec_a", body + b" ", header, now=1_010)
    # A captured request can't be replayed later, or with its time changed.
    assert not verify_signature("whsec_a", body, header, now=1_000 + 301)
    assert not verify_signature("whsec_a", body, header.replace("t=1000", "t=1300"), now=1_301)
    for junk in ("", "t=1000", "v1=x", "t=abc,v1=x", "nonsense", "t=1000,v1=é"):
        assert not verify_signature("whsec_a", body, junk, now=1_010)


# --- server-side request forgery -------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fd00::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
    ],
)
def test_private_addresses_are_refused(address):
    with pytest.raises(UnsafeUrl):
        check_url("https://shop.example.com/hook", lambda *_: [address])
    # One bad answer among good ones is enough to refuse.
    with pytest.raises(UnsafeUrl):
        check_url("https://shop.example.com/hook", lambda *_: ["93.184.216.34", address])


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example.com/hook",
        "ftp://shop.example.com/",
        "file:///etc/passwd",
        "https://user:pw@shop.example.com/",
        "https://shop.example.com:22/",
        "https://shop.example.com:99999/",
        "https:///hook",
        "https://shop.example.com/a b",
        "https://shop.example.com\\@10.0.0.1/",
        "https://shop.example.com/\r\nX-Evil: 1",
        "shop.example.com",
    ],
)
def test_odd_urls_are_refused(url):
    with pytest.raises(UnsafeUrl):
        check_url(url, lambda *_: ["93.184.216.34"])


def test_number_forms_of_localhost_are_refused():
    for host in ("127.0.0.1", "2130706433", "0x7f000001", "[::1]", "localhost"):
        with pytest.raises(UnsafeUrl):
            check_url(f"https://{host}/hook")


def test_the_connection_goes_to_the_checked_address():
    target = check_url("https://shop.example.com/hook?x=1", lambda *_: ["93.184.216.34"])
    assert target.url == "https://93.184.216.34:443/hook?x=1"
    assert (target.host, target.host_header) == ("shop.example.com", "shop.example.com")


def test_local_receivers_are_for_development_only(monkeypatch):
    monkeypatch.setattr(settings, "webhook_local_hosts", ("localhost:9000",))
    assert check_url("http://localhost:9000/").port == 9000
    with pytest.raises(UnsafeUrl):
        check_url("http://localhost:9001/")
    monkeypatch.setattr(settings, "app_env", "production")
    with pytest.raises(RuntimeError, match="WEBHOOK_LOCAL_HOSTS"):
        settings.check()


# --- delivery to a real server --------------------------------------------------------


class Receiver:
    def __init__(self):
        self.status = 200
        self.got: list[tuple[dict, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.got.append((dict(self.headers), body))
                self.send_response(outer.status)
                if outer.status in (301, 302, 307):
                    self.send_header("Location", f"http://localhost:{outer.port}/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def receiver(monkeypatch):
    r = Receiver()
    monkeypatch.setattr(settings, "webhook_local_hosts", (f"127.0.0.1:{r.port}",))
    yield r
    r.server.shutdown()
    r.server.server_close()


ALL = ["payment.completed", "payment.failed", "payment.refunded", "fraud.detected"]


def add_endpoint(anon, shop, receiver, events=ALL):  # noqa: F811
    made = anon.post(
        "/api/v1/merchant/webhooks",
        json={"url": f"http://127.0.0.1:{receiver.port}/hook", "events": events},
        headers=shop["head"],
    )
    assert made.status_code == 201, made.text
    url = f"/api/v1/merchant/webhooks/{made.json()['id']}"
    secret = anon.post(f"{url}/secret", headers=shop["head"]).json()["secret"]
    return url, secret


def test_a_sale_and_its_refund_reach_the_shop_signed(anon, accounts, shop, receiver):  # noqa: F811
    alice, _ = accounts
    _, secret = add_endpoint(anon, shop, receiver)
    txn = pay_session(anon, new_session(anon, shop)["id"], alice).json()
    anon.post(
        f"/api/v1/merchant/payments/{txn['id']}/refund", json={"pin": PIN}, headers=shop["head"]
    )
    drain()
    assert webhooks.deliver_due() == {"delivered": 2, "failed": 0}

    events = [json.loads(body) for _, body in receiver.got]
    assert {e["type"] for e in events} == {"payment.completed", "payment.refunded"}
    for head, body in receiver.got:
        assert verify_signature(secret, body, head["PayStream-Signature"])
        event = json.loads(body)
        assert head["PayStream-Event-Id"] == event["id"]
        assert event["livemode"] is False
        assert event["data"]["amount_cents"] == 1_250 and event["data"]["order_ref"] == "A-1"
        assert "alice" not in body.decode()  # the customer is not the shop's to know
    assert webhooks.deliver_due() == {"delivered": 0, "failed": 0}


def test_a_redelivered_event_makes_one_webhook(anon, accounts, shop, receiver):  # noqa: F811
    alice, _ = accounts
    add_endpoint(anon, shop, receiver)
    pay_session(anon, new_session(anon, shop)["id"], alice)
    drain()
    with SessionLocal() as db:
        event = db.scalar(select(OutboxEvent).where(OutboxEvent.topic == "payment.completed"))
    assert dispatch(event.topic, event.payload)["merchant-webhooks"] == "duplicate"
    with SessionLocal() as db:
        assert len(db.scalars(select(WebhookEvent)).all()) == 1


def test_failures_are_retried_with_growing_waits_then_given_up(anon, shop, receiver):  # noqa: F811
    url, _ = add_endpoint(anon, shop, receiver)
    receiver.status = 500
    assert anon.post(f"{url}/test", headers=shop["head"]).status_code == 202
    waits = []
    for _ in range(webhooks.MAX_ATTEMPTS):
        assert webhooks.deliver_due() == {"delivered": 0, "failed": 1}
        assert webhooks.deliver_due() == {"delivered": 0, "failed": 0}  # not due yet
        with SessionLocal() as db:
            d = db.scalar(select(WebhookDelivery))
            if d.next_attempt_at:
                waits.append(round((d.next_attempt_at - utcnow()).total_seconds(), -1))
                d.next_attempt_at = utcnow() - timedelta(seconds=1)
            db.commit()
    assert waits == sorted(waits) and len(waits) == len(webhooks.RETRY_WAITS)
    event = anon.get("/api/v1/merchant/events", headers=shop["head"]).json()[0]
    delivery = event["deliveries"][0]
    assert (delivery["status"], delivery["attempts"]) == ("failed", webhooks.MAX_ATTEMPTS)
    assert delivery["log"][0]["response_status"] == 500
    assert len({h["PayStream-Event-Id"] for h, _ in receiver.got}) == 1  # one id throughout

    receiver.status = 204
    resend = f"/api/v1/merchant/deliveries/{delivery['id']}/resend"
    assert anon.post(resend, headers=shop["head"]).status_code == 202
    assert webhooks.deliver_due() == {"delivered": 1, "failed": 0}


def test_redirects_are_not_followed(anon, shop, receiver):  # noqa: F811
    url, _ = add_endpoint(anon, shop, receiver)
    receiver.status = 302
    anon.post(f"{url}/test", headers=shop["head"])
    assert webhooks.deliver_due() == {"delivered": 0, "failed": 1}
    assert len(receiver.got) == 1


def test_a_name_that_turns_private_later_is_refused_when_sending(
    anon,
    shop,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setattr(webhooks, "resolve", lambda *_: ["93.184.216.34"])
    made = anon.post(
        "/api/v1/merchant/webhooks",
        json={"url": "https://shop.example.com/hook", "events": ALL},
        headers=shop["head"],
    ).json()
    monkeypatch.setattr(webhooks, "resolve", lambda *_: ["169.254.169.254"])
    anon.post(f"/api/v1/merchant/webhooks/{made['id']}/test", headers=shop["head"])
    assert webhooks.deliver_due() == {"delivered": 0, "failed": 1}
    with SessionLocal() as db:
        attempt = db.scalar(select(WebhookAttempt))
    assert attempt.response_status is None and "public internet" in attempt.error


def test_rolling_the_secret_and_isolation(anon, accounts, shop, receiver):  # noqa: F811
    url, secret = add_endpoint(anon, shop, receiver)
    rolled = anon.post(f"{url}/secret?roll=true", headers=shop["head"]).json()["secret"]
    assert rolled != secret
    stranger = headers_for(accounts[1])
    assert anon.post(f"{url}/secret", headers=stranger).status_code == 404
    anon.post(
        "/api/v1/merchant",
        json={"name": "Rival", "handle": "rival", "category": "gaming"},
        headers=stranger,
    )
    assert anon.post(f"{url}/secret", headers=stranger).status_code == 404
    assert anon.delete(url, headers=stranger).status_code == 404
    refused = anon.post(
        "/api/v1/merchant/webhooks",
        json={"url": "https://169.254.169.254/latest", "events": ALL},
        headers=stranger,
    )
    assert refused.status_code == 422


def test_only_chosen_events_are_sent(anon, accounts, shop, receiver):  # noqa: F811
    alice, _ = accounts
    add_endpoint(anon, shop, receiver, ["payment.refunded"])
    pay_session(anon, new_session(anon, shop)["id"], alice)
    drain()
    with SessionLocal() as db:
        db.execute(update(WebhookDelivery).values(next_attempt_at=utcnow()))
        db.commit()
    assert webhooks.deliver_due() == {"delivered": 0, "failed": 0}


def test_the_example_receiver_agrees_with_our_signature():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parent.parent / "examples" / "python" / "webhook_receiver.py"
    spec = importlib.util.spec_from_file_location("webhook_receiver", path)
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    body = b'{"id":"evt_1"}'
    assert example.is_genuine("whsec_a", body, sign("whsec_a", body))
    assert not example.is_genuine("whsec_b", body, sign("whsec_a", body))
    assert not example.is_genuine("whsec_a", body, sign("whsec_a", body, timestamp=1_000))


def test_an_unreachable_address_falls_back_to_the_next(anon, shop, receiver, monkeypatch):  # noqa: F811
    """`localhost`, and many real hosts, have an IPv6 address nothing listens on."""
    port = receiver.port
    monkeypatch.setattr(settings, "webhook_local_hosts", (f"shop.test:{port}",))
    monkeypatch.setattr(webhooks, "resolve", lambda *_: ["::1", "127.0.0.1"])
    made = anon.post(
        "/api/v1/merchant/webhooks",
        json={"url": f"http://shop.test:{port}/hook", "events": ["payment.completed"]},
        headers=shop["head"],
    )
    assert made.status_code == 201, made.text
    sent = anon.post(f"/api/v1/merchant/webhooks/{made.json()['id']}/test", headers=shop["head"])
    assert sent.status_code < 300
    webhooks.deliver_due()
    assert len(receiver.got) == 1
