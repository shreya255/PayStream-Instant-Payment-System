import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import observability
from app.api import (
    admin,
    admin_accounts,
    assistant,
    fraud,
    gateway,
    insights,
    merchant,
    notifications,
    routes,
    v1,
    wealth,
)
from app.config import settings
from app.context import (
    accept_correlation_id,
    get_correlation_id,
    reset_correlation_id,
    set_correlation_id,
)
from app.db import SessionLocal, engine
from app.events.publisher import backlog
from app.infra.store import store
from app.jobs import Scheduler
from app.logging_setup import configure_logging
from app.migrations import run_migrations
from app.models import ApiErrorLog
from app.seed import seed, seed_demo
from app.services import risk

configure_logging()
log = logging.getLogger("paystream")
access_log = logging.getLogger("paystream.access")

STATIC = Path(__file__).parent / "static"
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.check()
    run_migrations(engine)
    with SessionLocal() as db:
        seed(db)
        if settings.is_development and settings.seed_demo_data:
            seed_demo(db)
    if settings.fraud_screening_enabled:
        # Loading the fraud model takes a few seconds. Doing it now, off the startup
        # path, saves the first payment that wait. A failed load falls back to the rules.
        threading.Thread(target=risk.current_model, name="fraud-model-warmup", daemon=True).start()
    scheduler = Scheduler()
    if settings.run_jobs_in_process:
        scheduler.start()  # outbox publishing, reconciliation, retries, maintenance
    log.info(
        "PayStream started: event bus %s, store %s, jobs %s",
        settings.event_bus,
        store.ping(),
        "in process" if settings.run_jobs_in_process else "in Celery",
    )
    yield
    scheduler.shutdown()


app = FastAPI(
    title="PayStream API",
    version="1.0.0",
    description=(
        "Simulated instant payments. No real money moves. Sign in with "
        "`POST /api/v1/auth/login`, then send the access token as `Authorization: Bearer ...`. "
        "Amounts are integer cents."
    ),
    lifespan=lifespan,
)

# Strict for the web app. Swagger UI at /docs loads its scripts from a CDN, and the demo
# shop uses inline scripts, so neither gets this policy.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; media-src 'self' blob:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
NO_CSP = ("/docs", "/redoc", "/checkout.html")


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Gives each request an id (the caller's X-Request-ID if well formed), returns it,
    and logs one line per request: method, path without query, status, duration."""
    token = set_correlation_id(accept_correlation_id(request.headers.get("x-request-id")))
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = get_correlation_id()
        return response
    finally:
        observability.observe(request, status, time.perf_counter() - started)
        if request.url.path.startswith(("/api/", "/transfers", "/accounts", "/fraud", "/health")):
            access_log.info(
                "%s %s %s",
                request.method,
                request.url.path,
                status,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
        reset_correlation_id(token)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
    )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("text/html") and not request.url.path.startswith(NO_CSP):
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response


# --- errors: one shape everywhere ------------------------------------------------
# "detail" stays as it always was, for existing clients; "error" adds a stable code and
# the request id to quote when reporting a problem.

_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "invalid_request",
    429: "rate_limited",
    503: "unavailable",
}


def _error(status: int, detail, message: str, headers=None) -> JSONResponse:
    body = {
        "detail": detail,
        "error": {
            "code": _CODES.get(status, "error"),
            "message": message,
            "request_id": get_correlation_id(),
        },
    }
    return JSONResponse(jsonable_encoder(body), status_code=status, headers=headers)


def _keep_for_merchant(merchant_id: int, request: Request, status: int, message: str) -> None:
    with SessionLocal() as db:
        db.add(
            ApiErrorLog(
                merchant_id=merchant_id,
                method=request.method,
                path=request.url.path[:200],
                status=status,
                message=message[:300],
                request_id=get_correlation_id(),
            )
        )
        db.commit()


async def _note_api_error(request: Request, status: int, message: str) -> None:
    """A failed call made with a merchant's key shows up on that merchant's error page."""
    merchant_id = getattr(request.state, "api_merchant_id", None)
    if merchant_id is None or status == 429:  # a flood of refusals is not worth storing
        return
    try:
        await run_in_threadpool(_keep_for_merchant, merchant_id, request, status, message)
    except Exception:
        log.exception("could not store a merchant API error")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    message = exc.detail if isinstance(exc.detail, str) else "The request failed."
    await _note_api_error(request, exc.status_code, message)
    return _error(exc.status_code, exc.detail, message, getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    first = errors[0] if errors else {}
    where = ".".join(str(p) for p in first.get("loc", ())[1:]) or "request"
    message = f"{where}: {first.get('msg', 'is invalid')}"
    await _note_api_error(request, 422, message)
    # Leave out what was sent ("input"): it can hold a password or PIN.
    safe = [{k: v for k, v in e.items() if k in ("type", "loc", "msg")} for e in errors]
    return _error(422, safe, message)


@app.exception_handler(Exception)
async def unexpected_error(_request: Request, exc: Exception):
    log.exception("unhandled error", exc_info=exc)
    return _error(500, "Something went wrong on our side.", "Something went wrong on our side.")


# --- health ---------------------------------------------------------------------


@app.get("/health/live", tags=["Health"])
def live():
    """The process is up."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["Health"])
def ready():
    """Ready for traffic: the database answers, and Redis too when configured. Kafka is
    reported but not required: payments don't depend on it."""
    checks: dict[str, object] = {}
    healthy = True
    try:
        with SessionLocal() as db:
            db.execute(
                text("SELECT 1" if engine.dialect.name != "oracle" else "SELECT 1 FROM DUAL")
            )
            checks["outbox"] = backlog(db)
            db.commit()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"down: {type(exc).__name__}"
        healthy = False
    checks["store"] = store.ping()
    if checks["store"] == "down":
        healthy = False
    checks["event_bus"] = settings.event_bus
    return JSONResponse(
        {"status": "ok" if healthy else "unavailable", "checks": checks},
        status_code=200 if healthy else 503,
    )


app.include_router(v1.router)
app.include_router(notifications.router)
app.include_router(admin.router)
app.include_router(admin_accounts.router)
app.include_router(fraud.router)
app.include_router(merchant.router)
app.include_router(gateway.api)
app.include_router(gateway.checkout)
app.include_router(insights.router)
app.include_router(wealth.router)
app.include_router(assistant.router)
app.include_router(routes.router)


app.add_api_route("/metrics", observability.metrics, include_in_schema=False)
observability.start_tracing(app)


@app.get("/checkout.html", include_in_schema=False)
def checkout_demo():
    return FileResponse(STATIC / "checkout.html")


if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

NOT_BUILT = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>PayStream</title></head><body style="font-family:system-ui;margin:48px">
<h1>PayStream</h1><p>The web app is not built yet. Run <code>npm run build</code> in
<code>frontend/</code>, or start it with <code>npm run dev</code> and open
<a href="http://localhost:5173">localhost:5173</a>. The API is running:
<a href="/docs">/docs</a>.</p></body></html>"""


@app.get("/{path:path}", include_in_schema=False)
def web_app(path: str):
    """Serves the built React app. Unknown paths get index.html so client routes work."""
    if path.startswith("api/"):
        raise HTTPException(404, "Not Found")
    if path:
        candidate = (DIST / path).resolve()
        if candidate.is_file() and candidate.is_relative_to(DIST):
            return FileResponse(candidate)
    index = DIST / "index.html"
    if not index.is_file():
        return HTMLResponse(NOT_BUILT)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
