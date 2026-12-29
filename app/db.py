import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)

    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    # SQLite has no row locks: take the write lock at BEGIN so read-check-write
    # sequences serialize the way SELECT ... FOR UPDATE does on Oracle.
    @event.listens_for(engine, "connect")
    def _driver_autocommit(dbapi_conn, _record):
        dbapi_conn.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin_immediate(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


engine = make_engine(settings.database_url)
# expire_on_commit=False: settlement reads txn fields between commits without
# reopening a transaction (and its lock) while waiting on the bank.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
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
