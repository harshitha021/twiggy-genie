"""Genie chat endpoint: streaming (SSE) with visible tool calls (G1)."""
from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..db import session_scope
from ..errors import NotFound
from ..genie.agent import GenieAgent
from ..models import ChatSession
from .deps import current_user_id

router = APIRouter(prefix="/api", tags=["genie"])
UserId = Annotated[str, Depends(current_user_id)]
_agent: GenieAgent | None = None


def get_agent() -> GenieAgent:
    global _agent
    if _agent is None:
        _agent = GenieAgent()
    return _agent


def set_agent(agent: GenieAgent | None) -> None:
    global _agent
    _agent = agent


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chat")
def chat(body: ChatIn, uid: UserId):
    agent = get_agent()

    def stream():
        for ev in agent.run_turn(uid, body.session_id, body.message.strip()):
            yield _sse(ev)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/chat/{session_id}")
def history(session_id: str, uid: UserId):
    with session_scope() as s:
        row = s.get(ChatSession, session_id)
        if row is None or row.user_id != uid:
            raise NotFound("Chat session not found", code="SESSION_NOT_FOUND")
        return {"session_id": row.id, "messages": row.messages}
