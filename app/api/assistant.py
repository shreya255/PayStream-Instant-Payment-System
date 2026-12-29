"""The financial assistant's API: conversations and streamed answers.

Answers stream as Server-Sent Events from POST /api/v1/assistant/chat, one JSON object
per `data:` line:

    {"type": "conversation", "id": 7, "title": "..."}
    {"type": "notice", "text": "..."}                  the model is unavailable
    {"type": "status", "agent": "analytics", "text": "Adding up your spending"}
    {"type": "tool", "tool": "get_monthly_expenses", "args": {...}, "ok": true}
    {"type": "card", "card": {...}}                    figures for the web app to draw
    {"type": "token", "text": "..."}                   the draft answer, as written
    {"type": "done", "answer": "...", ...}             the checked answer: replaces the draft
    {"type": "error", "text": "..."}

Conversations belong to one user. Asking for another user's gets the same 404 as one
that doesn't exist.
"""

import json
import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.api.deps import CurrentUser, Db, Wallet
from app.api.limits import enforce
from app.assistant import graph, guard, llm
from app.assistant.tools import ToolBox
from app.config import settings
from app.models import ChatConversation, ChatMessage, utcnow
from app.schemas import as_utc
from app.services import insights

router = APIRouter(prefix="/api/v1/assistant", tags=["AI assistant"])
log = logging.getLogger("paystream.assistant")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=guard.MAX_QUESTION)
    conversation_id: int | None = None
    model: str | None = Field(default=None, max_length=120)


def _own(db: Db, user_id: int, conversation_id: int) -> ChatConversation:
    conversation = db.scalar(
        select(ChatConversation).where(
            ChatConversation.id == conversation_id, ChatConversation.user_id == user_id
        )
    )
    if conversation is None:
        raise HTTPException(404, "Conversation not found.")
    return conversation


def _message_out(m: ChatMessage) -> dict:
    meta = json.loads(m.meta) if m.meta else {}
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "cards": json.loads(m.cards) if m.cards else [],
        "model": meta.get("model"),
        "corrected": meta.get("corrected", False),
        "notice": meta.get("notice"),
        "tools": meta.get("tools", []),
        "created_at": as_utc(m.created_at),
    }


@router.get("/models")
def models(_user: CurrentUser):
    """The language models the assistant can use here, and the default."""
    cat = llm.catalog()
    return {
        "provider": cat.provider,
        "default": cat.default,
        "available": cat.reachable,
        "problem": cat.problem,
        "models": [{"id": m.id, "provider": m.provider, "name": m.name} for m in cat.models],
    }


@router.get("/conversations")
def conversations(db: Db, user: CurrentUser, limit: Annotated[int, Query(ge=1, le=100)] = 30):
    counts = (
        select(ChatMessage.conversation_id, func.count().label("n"))
        .group_by(ChatMessage.conversation_id)
        .subquery()
    )
    rows = db.execute(
        select(ChatConversation, counts.c.n)
        .outerjoin(counts, counts.c.conversation_id == ChatConversation.id)
        .where(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.updated_at.desc(), ChatConversation.id.desc())
        .limit(limit)
    ).all()
    return [
        {"id": c.id, "title": c.title, "updated_at": as_utc(c.updated_at), "messages": n or 0}
        for c, n in rows
    ]


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: int, db: Db, user: CurrentUser):
    c = _own(db, user.id, conversation_id)
    messages = db.scalars(
        select(ChatMessage).where(ChatMessage.conversation_id == c.id).order_by(ChatMessage.id)
    )
    return {
        "id": c.id,
        "title": c.title,
        "updated_at": as_utc(c.updated_at),
        "messages": [_message_out(m) for m in messages],
    }


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: Db, user: CurrentUser):
    c = _own(db, user.id, conversation_id)
    db.execute(delete(ChatMessage).where(ChatMessage.conversation_id == c.id))
    db.delete(c)
    db.commit()


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str, ensure_ascii=False)}\n\n"


def _title(question: str) -> str:
    text = " ".join(question.split())
    return text if len(text) <= 60 else text[:57].rstrip() + "..."


@router.post("/chat")
def chat(body: ChatIn, db: Db, user: CurrentUser, wallet: Wallet):
    """Answers one question about the signed-in user's own wallet, streamed."""
    enforce("assistant", user.id)
    user_id = user.id
    # Ends the read the sign-in check began, so no database lock waits on the model list.
    db.commit()
    model_id, problem = llm.resolve(body.model)

    if body.conversation_id is not None:
        conversation = _own(db, user_id, body.conversation_id)
    else:
        conversation = ChatConversation(user_id=user_id, title=_title(body.message))
        db.add(conversation)
        db.flush()
    earlier = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation.id)
        .order_by(ChatMessage.id.desc())
        .limit(settings.assistant_history_messages)
    ).all()[::-1]
    last_intent = None
    for m in reversed(earlier):
        if m.role == "assistant" and m.meta:
            last_intent = json.loads(m.meta).get("intent")
            break
    db.add(ChatMessage(conversation_id=conversation.id, role="user", content=body.message))
    conversation.updated_at = utcnow()
    categories = insights.category_names(db, user)
    conversation_id, title = conversation.id, conversation.title
    db.commit()  # nothing stays locked while the model works

    chat_model = None
    if model_id:
        try:
            chat_model = llm.chat_model(model_id)
        except Exception as exc:  # a misconfigured provider: answer from the data
            model_id, problem = None, f"the model could not be set up ({type(exc).__name__})"
    notice = None
    if chat_model is None:
        notice = (
            f"The language model isn't available: {(problem or 'none is set up').rstrip('.')}. "
            "Answers come straight from your data until it is."
        )

    toolbox = ToolBox(db, user, wallet)
    state = {
        "question": body.message,
        "history": [(m.role, m.content) for m in earlier],
        "last_intent": last_intent,
    }
    context = {
        "toolbox": toolbox,
        "llm": chat_model,
        "model_id": model_id,
        "today": utcnow().date(),
        "categories": categories,
    }

    def events() -> Iterator[str]:
        yield _sse({"type": "conversation", "id": conversation_id, "title": title})
        if notice:
            yield _sse({"type": "notice", "text": notice})
        cards: list[dict] = []
        tools: list[str] = []
        final: dict = {}
        try:
            for mode, chunk in graph.WORKFLOW.stream(
                state,
                {"configurable": {"context": context}},
                stream_mode=["custom", "values"],
            ):
                if mode == "custom":
                    if chunk.get("type") == "card":
                        cards.append(chunk["card"])
                    elif chunk.get("type") == "tool":
                        tools.append(chunk["tool"])
                    yield _sse(chunk)
                else:
                    final = chunk
        except Exception:
            log.exception("assistant workflow failed")
            db.rollback()
            yield _sse({"type": "error", "text": "Something went wrong answering that."})
            return
        db.rollback()  # the tools only read: nothing of theirs is kept
        answer = final.get("answer") or "I couldn't answer that."
        run_notice = notice or final.get("model_error")
        used_model = model_id if final.get("used_model") else None
        meta = {
            "intent": final.get("intent"),
            "blocked": final.get("blocked"),
            "tools": tools,
            "model": used_model,
            "corrected": bool(final.get("corrected")),
            "unsupported_values": len(final.get("problems") or []),
            "notice": run_notice,
        }
        message = ChatMessage(
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
            cards=json.dumps(cards, default=str) if cards else None,
            meta=json.dumps(meta, default=str),
        )
        db.add(message)
        db.commit()
        yield _sse(
            {
                "type": "done",
                "message_id": message.id,
                "answer": answer,
                "model": used_model,
                "corrected": meta["corrected"],
                "notice": run_notice,
                "intent": (final.get("intent") or {}).get("name"),
                "blocked": final.get("blocked"),
                "tools": tools,
            }
        )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
