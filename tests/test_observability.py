import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import observability
from app.config import settings
from tests.conftest import pay


def test_metrics_describe_the_platform_without_people(client, accounts, monkeypatch):
    pay(client, "bob", 1_234, "m1")
    client.get("/api/v1/transactions/1")
    client.get("/api/v1/nothing-here-12345")
    monkeypatch.setattr(observability.PlatformCollector, "CACHE_SECONDS", -1)
    text = client.get("/metrics").text
    assert 'paystream_payments{status="COMPLETED"} 1.0' in text
    assert 'paystream_up{dependency="database"} 1.0' in text
    assert 'paystream_job_failures{job="deliver_webhooks"}' in text
    assert "/api/v1/transactions/{txn_id}" in text
    assert "/api/v1/transactions/1" not in text and "nothing-here-12345" not in text
    assert "alice" not in text and "1234" not in text


def test_metrics_are_closed_outside_development(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    assert client.get("/metrics").status_code == 404
    monkeypatch.setattr(settings, "metrics_token", "scrape-me")
    assert client.get("/metrics").status_code == 401
    good = {"Authorization": "Bearer scrape-me"}
    assert client.get("/metrics", headers=good).status_code == 200


def test_metrics_survive_a_database_outage(client, monkeypatch):
    monkeypatch.setattr(observability.PlatformCollector, "CACHE_SECONDS", -1)

    def down():
        raise ConnectionError

    monkeypatch.setattr(observability, "SessionLocal", down)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert 'paystream_up{dependency="database"} 0.0' in resp.text


def test_traces_reach_an_otlp_collector(monkeypatch):
    got = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Collector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", address)
    monkeypatch.setattr(settings, "otlp_endpoint", address)
    from opentelemetry import trace
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    small = FastAPI()
    small.get("/hello/{name}")(lambda name: {"ok": True})
    try:
        assert observability.start_tracing(small)
        assert TestClient(small).get("/hello/world").json() == {"ok": True}
        trace.get_tracer_provider().force_flush(5_000)
    finally:
        SQLAlchemyInstrumentor().uninstrument()
        server.shutdown()
        server.server_close()
    assert got and got[0][0] == "/v1/traces"
    assert b"/hello/{name}" in got[0][1]


def test_health_endpoints(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and json.loads(ready.text)["checks"]["database"] == "ok"
