import logging
import random
import sqlite3
import time
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import HTTPConnection

from app.config import settings

READ_ONLY = "paystream_read_only"


SQLITE_WAIT_SECONDS = 30


def _begin_write(conn) -> None:
    """Takes SQLite's write lock. SQLite's own waiting sleeps longer after every miss, so
    under load a waiter keeps losing to newcomers; short, even retries share it fairly."""
    raw = conn.connection.driver_connection
    deadline = time.monotonic() + SQLITE_WAIT_SECONDS
    raw.execute("PRAGMA busy_timeout=0")
    try:
        while time.monotonic() < deadline:
            try:
                raw.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc):
                    raise
                time.sleep(0.002 + random.random() * 0.004)
        conn.exec_driver_sql("BEGIN IMMEDIATE")  # the last try, for SQLAlchemy's own error
    finally:
        raw.execute(f"PRAGMA busy_timeout={SQLITE_WAIT_SECONDS * 1000}")


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)

    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": SQLITE_WAIT_SECONDS}
    )

    # SQLite has no row locks: take the write lock at BEGIN so read-check-write
    # sequences serialize the way SELECT ... FOR UPDATE does on Oracle. Transactions
    # marked as reads don't: with the write-ahead log they see a consistent snapshot
    # and neither wait for a writer nor hold one up.
    @event.listens_for(engine, "connect")
    def _driver_autocommit(dbapi_conn, _record):
        dbapi_conn.isolation_level = None
        dbapi_conn.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(engine, "begin")
    def _begin_immediate(conn):
        if conn.get_execution_options().get(READ_ONLY, False):
            conn.exec_driver_sql("BEGIN")
        else:
            _begin_write(conn)

    return engine


engine = make_engine(settings.database_url)
# expire_on_commit=False: settlement reads txn fields between commits without
# reopening a transaction (and its lock) while waiting on the bank.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def start_read(db: Session) -> None:
    """Marks the session's next transaction as a read, unless one is already open."""
    if not db.in_transaction():
        db.connection(execution_options={READ_ONLY: True})


def get_db(request: HTTPConnection):
    """The request's session. A GET's first transaction is a read. The few GETs that also
    write something (an audit entry, say) commit first to end that read: writing from a
    snapshot another request has moved past would fail on SQLite."""
    with SessionLocal() as db:
        if request.scope.get("method") == "GET":
            start_read(db)
        yield db


# --- retrying transactions that lost a lock race ------------------------------------

log = logging.getLogger("paystream.db")
T = TypeVar("T")
_RETRYABLE_STATES = {"40001", "40P01"}  # serialization failure, deadlock (PostgreSQL)
_RETRYABLE_TEXT = ("ora-00060", "ora-08177", "deadlock", "database is locked")


def is_retryable(exc: BaseException) -> bool:
    """A deadlock, serialization failure or lock timeout: nothing was saved, and running
    the same unit of work again is safe."""
    if not isinstance(exc, DBAPIError) or isinstance(exc, IntegrityError):
        return False
    orig = exc.orig
    if getattr(orig, "pgcode", None) in _RETRYABLE_STATES:
        return True
    text = str(orig).lower()
    return any(marker in text for marker in _RETRYABLE_TEXT)


def with_retries(db: Session, work: Callable[[], T], attempts: int = 3) -> T:
    """Runs one unit of work (which commits), rolling back and retrying it when the
    database picks it as a deadlock victim. Other errors pass straight through."""
    for attempt in range(1, attempts + 1):
        try:
            return work()
        except DBAPIError as exc:
            db.rollback()
            if not is_retryable(exc) or attempt == attempts:
                raise
            log.warning("transaction retried after %s (attempt %d)", type(exc).__name__, attempt)
            time.sleep(0.02 * 2**attempt + random.random() * 0.02)
    raise AssertionError("unreachable")


# --- after a commit ---------------------------------------------------------------


@event.listens_for(SessionLocal, "after_commit")
def _after_commit(session: Session) -> None:
    # Cached dashboards of wallets whose balances just changed are now stale.
    touched = session.info.pop("touched_wallets", None)
    if touched:
        from app.infra.store import store

        for wallet_id in touched:
            store.bump(f"summary:{wallet_id}")
    # New outbox events: wake the publisher instead of waiting for its next tick.
    if session.info.pop("outbox_added", False):
        from app.events.outbox import wake

        wake.set()


@event.listens_for(SessionLocal, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop("touched_wallets", None)
    session.info.pop("outbox_added", None)
