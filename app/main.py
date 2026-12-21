import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes, v1
from app.config import settings
from app.db import SessionLocal, engine
from app.migrations import run_migrations
from app.seed import seed, seed_demo
from app.services import settlement

log = logging.getLogger("paystream")

STATIC = Path(__file__).parent / "static"
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def _reconcile_loop(stop: threading.Event) -> None:
    """Rechecks payments still waiting on the bank. Stops with the server."""
    while not stop.wait(settings.reconcile_interval_seconds):
        try:
            with SessionLocal() as db:
                for txn_id in settlement.stuck_transaction_ids(db):
                    settlement.reconcile(db, txn_id, settlement.get_bank())
        except Exception:
            log.exception("reconciliation pass failed")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    run_migrations(engine)
    with SessionLocal() as db:
        seed(db)
        if settings.is_development and settings.seed_demo_data:
            seed_demo(db)
    stop = threading.Event()
    if settings.reconcile_interval_seconds > 0:
        threading.Thread(target=_reconcile_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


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


app.include_router(v1.router)
app.include_router(routes.router)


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
