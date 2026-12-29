"""Per-request context: the correlation id that ties a request to everything it causes.

The id arrives in an X-Request-ID header or is generated, and follows the work into
status history, ledger journals, outbox events and, through the events, into consumers.
"""

import logging
import re
import uuid
from contextvars import ContextVar

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_VALID = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def accept_correlation_id(supplied: str | None) -> str:
    """The caller's id if it is well formed, otherwise a fresh one. Never trust it blindly:
    it ends up in logs, so anything that could break a log line is replaced."""
    return supplied if supplied and _VALID.fullmatch(supplied) else new_correlation_id()


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def set_correlation_id(value: str | None):
    return _correlation_id.set(value)


def reset_correlation_id(token) -> None:
    _correlation_id.reset(token)


class CorrelationFilter(logging.Filter):
    """Adds request_id to every log record, for the log format."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_correlation_id() or "-"
        return True
