"""Live pushes to signed-in browsers over WebSockets.

Each API process keeps its own open sockets. push() can be called from any thread (the
event consumers run outside the server's event loop). With Redis configured, pushes go
through Redis pub/sub so a user connected to another API process still gets them;
without it, only this process's sockets are reached.

Messages carry what changed, never balances: the browser refetches through the normal,
authorised API.
"""

import asyncio
import json
import logging
import threading
from collections import defaultdict

from fastapi import WebSocket

from app.infra.store import store

log = logging.getLogger("paystream.realtime")
CHANNEL = "paystream:push"
SESSION_ENDED = "session_ended"


class Hub:
    def __init__(self) -> None:
        self._sockets: dict[int, set[WebSocket]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._listener: threading.Thread | None = None

    async def connect(self, user_id: int, ws: WebSocket) -> None:
        self._loop = asyncio.get_running_loop()
        with self._lock:
            self._sockets[user_id].add(ws)
        self._ensure_listener()

    def disconnect(self, user_id: int, ws: WebSocket) -> None:
        with self._lock:
            self._sockets[user_id].discard(ws)
            if not self._sockets[user_id]:
                del self._sockets[user_id]

    def connected(self, user_id: int) -> int:
        with self._lock:
            return len(self._sockets.get(user_id, ()))

    def push(self, user_id: int, message: dict) -> None:
        client = store.redis_client()
        if client is not None:
            try:
                client.publish(CHANNEL, json.dumps({"user_id": user_id, "message": message}))
                return
            except Exception as exc:
                log.warning("Redis publish failed (%s); pushing locally", type(exc).__name__)
        self._deliver(user_id, message)

    def end_sessions(self, user_id: int) -> None:
        """Closes a person's sockets in every API process."""
        self.push(user_id, {"type": SESSION_ENDED})

    def _deliver(self, user_id: int, message: dict) -> None:
        with self._lock:
            sockets = list(self._sockets.get(user_id, ()))
        loop = self._loop
        if not sockets or loop is None or loop.is_closed():
            return
        for ws in sockets:
            asyncio.run_coroutine_threadsafe(self._send(user_id, ws, message), loop)

    async def _send(self, user_id: int, ws: WebSocket, message: dict) -> None:
        try:
            if message.get("type") == SESSION_ENDED:
                await ws.close(code=4401, reason="Signed out.")
                return
            await ws.send_json(message)
        except Exception:
            self.disconnect(user_id, ws)

    def _ensure_listener(self) -> None:
        """With Redis, one thread per process relays pub/sub messages to local sockets."""
        if self._listener is not None or store.redis_client() is None:
            return
        self._listener = threading.Thread(target=self._listen, name="push-relay", daemon=True)
        self._listener.start()

    def _listen(self) -> None:
        import time

        while True:
            try:
                pubsub = store.redis_client().pubsub(ignore_subscribe_messages=True)
                pubsub.subscribe(CHANNEL)
                for item in pubsub.listen():
                    data = json.loads(item["data"])
                    self._deliver(int(data["user_id"]), data["message"])
            except Exception as exc:
                log.warning("push relay lost Redis (%s); reconnecting", type(exc).__name__)
                time.sleep(2)


hub = Hub()
