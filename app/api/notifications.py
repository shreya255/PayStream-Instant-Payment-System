"""Notifications: history, unread counts, read state, and the live WebSocket.

Browsers can't send an Authorization header when opening a WebSocket, and an access
token in the URL would end up in logs. So the page first asks for a ticket (with its
access token), then opens /api/v1/notifications/ws?ticket=... The ticket is random,
single-use and lives 30 seconds.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser, Db
from app.api.limits import enforce
from app.db import SessionLocal
from app.infra.store import store
from app.models import utcnow
from app.realtime import hub
from app.schemas import NotificationOut, NotificationPage, ReadIn, UnreadOut, WsTicketOut
from app.services import notifications

router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])
TICKET_SECONDS = 30


def _out(n) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        kind=n.kind,
        title=n.title,
        body=n.body,
        transaction_id=n.transaction_id,
        created_at=n.created_at,
        read=n.read_at is not None,
    )


@router.get("", response_model=NotificationPage)
def list_notifications(
    db: Db,
    user: CurrentUser,
    unread_only: bool = False,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    rows = notifications.page(db, user.id, unread_only, before_id, limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]
    return NotificationPage(
        items=[_out(n) for n in rows],
        unread=notifications.unread_count(db, user.id),
        next_before_id=rows[-1].id if more and rows else None,
    )


@router.get("/unread-count", response_model=UnreadOut)
def unread_count(db: Db, user: CurrentUser):
    return UnreadOut(unread=notifications.unread_count(db, user.id))


@router.patch("/{notification_id}", response_model=NotificationOut)
def mark(notification_id: int, body: ReadIn, db: Db, user: CurrentUser):
    """Marks one notification read or unread."""
    n = notifications.own(db, user.id, notification_id)
    if n is None:
        raise HTTPException(404, "Notification not found.")
    n.read_at = (n.read_at or utcnow()) if body.read else None
    db.commit()
    return _out(n)


@router.post("/read-all", response_model=UnreadOut)
def read_all(db: Db, user: CurrentUser):
    notifications.mark_all_read(db, user.id)
    return UnreadOut(unread=0)


@router.post("/ws-ticket", response_model=WsTicketOut)
def ws_ticket(request: Request, user: CurrentUser):
    enforce("ws_ticket", user.id)
    ticket = store.issue_ticket("ws", str(user.id), TICKET_SECONDS)
    return WsTicketOut(ticket=ticket, expires_in=TICKET_SECONDS)


@router.websocket("/ws")
async def live(ws: WebSocket, ticket: str = ""):
    """Pushes {"type": "notification", ...} as things happen. Send "ping" to get "pong"."""
    user_id = store.redeem_ticket("ws", ticket)
    if user_id is None:
        await ws.close(code=4401, reason="Ask for a new ticket.")
        return
    uid = int(user_id)
    await ws.accept()
    await hub.connect(uid, ws)
    try:
        await ws.send_json({"type": "hello", "unread": await run_in_threadpool(_unread, uid)})
        while True:
            message = await ws.receive_text()
            if message == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(uid, ws)


def _unread(user_id: int) -> int:
    with SessionLocal() as db:
        return notifications.unread_count(db, user_id)
