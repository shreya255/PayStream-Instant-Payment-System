"""Short-lived shared state: rate limits, caches, job locks, one-time tickets, revocations.

Backed by Redis when REDIS_URL is set, otherwise by an in-process stand-in that behaves
the same for a single API process. Nothing here is authoritative for money: balances,
ledger entries and transactions live only in the database. If Redis stops answering,
calls fall back to the in-process store and log a warning, so an outage degrades rate
limiting and caching instead of taking payments down.
"""

import json
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from app.config import settings

log = logging.getLogger("paystream.store")
PREFIX = "paystream:"


class MemoryBackend:
    """Dictionary with expiry. Thread-safe; per process."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float | None]] = {}
        self._lock = threading.Lock()

    def _live(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        value, expires = item
        if expires is not None and expires <= time.monotonic():
            del self._data[key]
            return None
        return value

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._live(key)

    def set(self, key: str, value: str, ttl: float) -> None:
        with self._lock:
            self._data[key] = (value, time.monotonic() + ttl)

    def set_nx(self, key: str, value: str, ttl: float) -> bool:
        with self._lock:
            if self._live(key) is not None:
                return False
            self._data[key] = (value, time.monotonic() + ttl)
            return True

    def delete(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._data.pop(key, None)

    def delete_if(self, key: str, value: str) -> None:
        with self._lock:
            if self._live(key) == value:
                del self._data[key]

    def getdel(self, key: str) -> str | None:
        with self._lock:
            value = self._live(key)
            self._data.pop(key, None)
            return value

    def incr(self, key: str, ttl: float) -> tuple[int, float]:
        """Adds one; the first increment starts the window. Returns (count, seconds left)."""
        with self._lock:
            now = time.monotonic()
            item = self._data.get(key)
            if item is None or (item[1] is not None and item[1] <= now):
                self._data[key] = ("1", now + ttl)
                return 1, ttl
            count = int(item[0]) + 1
            self._data[key] = (str(count), item[1])
            return count, (item[1] or now) - now

    def ping(self) -> bool:
        return True

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class RedisBackend:
    def __init__(self, client) -> None:
        self.client = client

    def get(self, key: str) -> str | None:
        return self.client.get(key)

    def set(self, key: str, value: str, ttl: float) -> None:
        self.client.set(key, value, px=max(1, int(ttl * 1000)))

    def set_nx(self, key: str, value: str, ttl: float) -> bool:
        return bool(self.client.set(key, value, nx=True, px=max(1, int(ttl * 1000))))

    def delete(self, *keys: str) -> None:
        if keys:
            self.client.delete(*keys)

    def delete_if(self, key: str, value: str) -> None:
        # WATCH/MULTI rather than a Lua script, so it also works where scripting is off.
        import redis

        with self.client.pipeline() as pipe:
            try:
                pipe.watch(key)
                if pipe.get(key) == value:
                    pipe.multi()
                    pipe.delete(key)
                    pipe.execute()
            except redis.WatchError:
                pass  # changed meanwhile: no longer ours

    def getdel(self, key: str) -> str | None:
        return self.client.getdel(key)

    def incr(self, key: str, ttl: float) -> tuple[int, float]:
        pipe = self.client.pipeline()
        pipe.set(key, 0, ex=max(1, int(ttl)), nx=True)  # starts the window once
        pipe.incr(key)
        pipe.ttl(key)
        _, count, left = pipe.execute()
        return int(count), float(left if left and left > 0 else ttl)

    def ping(self) -> bool:
        return bool(self.client.ping())


class Store:
    def __init__(self) -> None:
        self.memory = MemoryBackend()
        self._redis: RedisBackend | None = None
        self._configured = False
        self._warned = False

    # -- wiring ---------------------------------------------------------------------

    def use_redis(self, client) -> None:
        """Points the store at a Redis client (tests pass a fakeredis client)."""
        self._redis = RedisBackend(client) if client is not None else None
        self._configured = True

    def _backend(self) -> MemoryBackend | RedisBackend:
        if not self._configured:
            self._configured = True
            if settings.redis_url:
                import redis

                client = redis.Redis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_timeout=1,
                    socket_connect_timeout=1,
                )
                self._redis = RedisBackend(client)
        return self._redis or self.memory

    @property
    def uses_redis(self) -> bool:
        return isinstance(self._backend(), RedisBackend)

    def _call(self, op: str, *args):
        backend = self._backend()
        try:
            return getattr(backend, op)(*args)
        except Exception as exc:  # redis.RedisError, OSError
            if backend is self.memory:
                raise
            if not self._warned:
                log.warning(
                    "Redis unavailable (%s); using the in-process store", type(exc).__name__
                )
                self._warned = True
            return getattr(self.memory, op)(*args)

    def ping(self) -> str:
        """'redis', 'memory', or 'down' (Redis configured but not answering)."""
        backend = self._backend()
        if backend is self.memory:
            return "memory"
        try:
            backend.ping()
            self._warned = False
            return "redis"
        except Exception:
            return "down"

    # -- rate limits -----------------------------------------------------------------

    def hit(self, action: str, subject: str, limit: int, window: int) -> tuple[bool, int]:
        """Counts one request. Returns (allowed, seconds until the window resets)."""
        count, left = self._call("incr", f"{PREFIX}rl:{action}:{subject}", window)
        return count <= limit, max(1, int(left + 0.999))

    # -- cache -----------------------------------------------------------------------

    def cache_get(self, key: str) -> Any | None:
        raw = self._call("get", f"{PREFIX}cache:{key}")
        return None if raw is None else json.loads(raw)

    def cache_set(self, key: str, value: Any, ttl: float) -> None:
        self._call("set", f"{PREFIX}cache:{key}", json.dumps(value), ttl)

    def cache_delete(self, *keys: str) -> None:
        self._call("delete", *(f"{PREFIX}cache:{k}" for k in keys))

    # Generations make invalidation race-free: a value is cached under the generation
    # that was current when its computation started, and invalidating bumps the
    # generation, so a value computed from data that changed meanwhile is never read.
    def generation(self, name: str) -> int:
        raw = self._call("get", f"{PREFIX}gen:{name}")
        return int(raw) if raw else 0

    def bump(self, name: str) -> None:
        self._call("incr", f"{PREFIX}gen:{name}", 86400)

    # -- locks -----------------------------------------------------------------------

    @contextmanager
    def lock(self, name: str, ttl: float = 60) -> Iterator[bool]:
        """Yields True if this caller holds the lock. Never blocks: a second caller gets
        False and should skip its run. Expires after ttl in case the holder dies."""
        key, token = f"{PREFIX}lock:{name}", uuid.uuid4().hex
        acquired = self._call("set_nx", key, token, ttl)
        try:
            yield acquired
        finally:
            if acquired:
                self._call("delete_if", key, token)

    # -- one-time tickets ----------------------------------------------------------

    def issue_ticket(self, purpose: str, value: str, ttl: float) -> str:
        ticket = secrets.token_urlsafe(24)
        self._call("set", f"{PREFIX}ticket:{purpose}:{ticket}", value, ttl)
        return ticket

    def redeem_ticket(self, purpose: str, ticket: str) -> str | None:
        """The ticket's value, once. A second redeem, or an expired ticket, gives None."""
        if not ticket or len(ticket) > 64:
            return None
        return self._call("getdel", f"{PREFIX}ticket:{purpose}:{ticket}")

    # -- session revocation --------------------------------------------------------

    def revoke_session(self, sid: str, ttl: float) -> None:
        self._call("set", f"{PREFIX}revoked:sid:{sid}", "1", ttl)

    def session_revoked(self, sid: str) -> bool:
        return self._call("get", f"{PREFIX}revoked:sid:{sid}") is not None

    def revoke_tokens_before(self, user_id: int, issued_before: float, ttl: float) -> None:
        self._call("set", f"{PREFIX}revoked:user:{user_id}", str(issued_before), ttl)

    def tokens_revoked_before(self, user_id: int) -> float | None:
        raw = self._call("get", f"{PREFIX}revoked:user:{user_id}")
        return None if raw is None else float(raw)

    # -- pub/sub (live notifications across processes) -----------------------------

    def redis_client(self):
        backend = self._backend()
        return backend.client if isinstance(backend, RedisBackend) else None


store = Store()
