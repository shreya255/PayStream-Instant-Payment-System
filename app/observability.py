"""Prometheus metrics and optional OpenTelemetry tracing.

HTTP figures are counted in this process, labelled by route template, never by raw path
(ids in labels would grow without limit and leak into the metrics). Payment figures are
read from the database when Prometheus asks, so they are right however many processes
run. Nothing here carries a person, an amount or a token.
"""

import hmac
import logging
import time

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal, engine
from app.events.publisher import backlog
from app.infra.store import store
from app.jobs import status as job_status
from app.models import (
    DeadLetter,
    Status,
    Transaction,
    TxnKind,
    WebhookDelivery,
)
from app.services import settlement

log = logging.getLogger("paystream.metrics")
registry = CollectorRegistry()
REQUESTS = Histogram(
    "paystream_http_request_duration_seconds",
    "Time to answer an API request",
    ["method", "route", "status"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
    registry=registry,
)


def observe(request: Request, status: int, seconds: float) -> None:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path in ("/metrics", "/{path:path}"):
        return
    # Whatever matched no route shares one label, so a scanner can't create new series.
    REQUESTS.labels(request.method if path else "OTHER", path or "unmatched", str(status)).observe(
        seconds
    )


def _gauge(name: str, text: str, values: dict[str, float], label: str) -> GaugeMetricFamily:
    family = GaugeMetricFamily(f"paystream_{name}", text, labels=[label])
    for key, value in values.items():
        family.add_metric([key], value)
    return family


class PlatformCollector:
    """Payment and queue figures, read at most every few seconds."""

    CACHE_SECONDS = 5

    def __init__(self) -> None:
        self._at = 0.0
        self._families: list[GaugeMetricFamily] = []

    def collect(self):
        if time.monotonic() - self._at > self.CACHE_SECONDS or not self._families:
            self._families = self._read()
            self._at = time.monotonic()
        return iter(self._families)

    def _read(self) -> list[GaugeMetricFamily]:
        up = {"database": 1.0, "store": 0.0 if store.ping() == "down" else 1.0}
        families: list[GaugeMetricFamily] = []
        try:
            with SessionLocal() as db:
                by_status = dict(
                    db.execute(
                        select(Transaction.status, func.count())
                        .where(Transaction.kind == TxnKind.TRANSFER)
                        .group_by(Transaction.status)
                    ).all()
                )
                flagged = db.scalar(
                    select(func.count()).select_from(Transaction).where(Transaction.fraud_flagged)
                )
                letters = db.scalar(
                    select(func.count())
                    .select_from(DeadLetter)
                    .where(DeadLetter.resolved_at.is_(None))
                )
                hooks = dict(
                    db.execute(
                        select(WebhookDelivery.status, func.count()).group_by(
                            WebhookDelivery.status
                        )
                    ).all()
                )
                held = settlement.held_summary(db)
                outbox = backlog(db)
                db.commit()
            families = [
                _gauge(
                    "payments",
                    "Payments in each state",
                    {s.value: by_status.get(s.value, 0) for s in Status},
                    "status",
                ),
                _gauge(
                    "alerts",
                    "Things that may need a person",
                    {"fraud_flagged": flagged, "dead_letters_open": letters},
                    "kind",
                ),
                _gauge("reconciliation", "Payments without a final outcome", held, "state"),
                _gauge("outbox_events", "Events in the outbox", outbox, "state"),
                _gauge(
                    "webhook_deliveries",
                    "Merchant webhook deliveries",
                    {s: hooks.get(s, 0) for s in ("pending", "succeeded", "failed")},
                    "status",
                ),
            ]
        except Exception as exc:
            log.warning("metrics could not read the database: %s", type(exc).__name__)
            up["database"] = 0.0
        jobs = job_status()
        families.append(
            _gauge(
                "job_failures",
                "Background job failures in the last day",
                {name: j["failures_today"] for name, j in jobs.items()},
                "job",
            )
        )
        families.append(_gauge("up", "Whether a dependency answers", up, "dependency"))
        return families


registry.register(PlatformCollector())


def metrics(request: Request) -> Response:
    """For Prometheus. Open in development; elsewhere it needs METRICS_TOKEN."""
    if settings.metrics_token:
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not hmac.compare_digest(given.encode(), settings.metrics_token.encode()):
            return Response(status_code=401)
    elif not settings.is_development:
        return Response(status_code=404)
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)


def start_tracing(app: FastAPI) -> bool:
    """Sends traces of requests and SQL statements to an OTLP collector, when
    OTEL_EXPORTER_OTLP_ENDPOINT is set. Statements are recorded with placeholders,
    without their values."""
    if not settings.otlp_endpoint:
        return False
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "paystream-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    # WebSocket tickets travel in a query string, so that route is left out.
    FastAPIInstrumentor.instrument_app(
        app, tracer_provider=provider, excluded_urls="metrics,health,notifications/ws"
    )
    SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)
    return True
