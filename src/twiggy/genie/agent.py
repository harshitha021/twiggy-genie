"""Genie agent orchestration: session persistence, consent gate, brain selection, streaming events."""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Iterator

from ..config import get_settings
from ..db import session_scope
from ..errors import NotFound
from ..models import ChatSession
from ..services import memory, users
from .consent import ConsentGate
from .format import render_preview
from .gateway import ToolGateway
from .llm import LLMBrain
from .parser import stated_allergens
from .rules import RuleBrain
from .turn import Turn

log = logging.getLogger("twiggy.genie")
_DONE = object()
MAX_HISTORY = 24


class GenieAgent:
    def __init__(self, brain=None, fallback=None):
        s = get_settings()
        self.brain = brain or (LLMBrain() if s.llm_enabled else RuleBrain())
        self.fallback = fallback if fallback is not None else RuleBrain()

    # ------------------------------------------------------------------ public API
    def run_turn(self, user_id: str, session_id: str | None, text: str) -> Iterator[dict]:
        """Yield events: session, tool_call, tool_result, delta, message, confirmation, cart, done | error."""
        q: queue.Queue = queue.Queue()

        def worker():
            try:
                self._execute(user_id, session_id, text, q.put)
            except Exception as e:  # never leave the stream hanging
                log.exception("genie turn failed")
                q.put({"type": "error", "message": "Something went wrong on my side. Please try again."})
                _ = e
            finally:
                q.put(_DONE)

        threading.Thread(target=worker, daemon=True, name="genie-turn").start()
        while True:
            ev = q.get()
            if ev is _DONE:
                return
            yield ev

    def run_turn_sync(self, user_id: str, session_id: str | None, text: str) -> dict:
        """Run a whole turn and return a summary (used by evals and tests)."""
        events = list(self.run_turn(user_id, session_id, text))
        msg = next((e for e in reversed(events) if e["type"] == "message"), None)
        done = next((e for e in reversed(events) if e["type"] == "done"), {})
        return {
            "text": msg["text"] if msg else "", "events": events, "session_id": next((e["session_id"] for e in events if e["type"] == "session"), None),
            "stats": done, "error": next((e for e in events if e["type"] == "error"), None),
        }

    # ------------------------------------------------------------------ internals
    def _execute(self, user_id: str, session_id: str | None, text: str, emit) -> None:
        s = get_settings()
        started = time.perf_counter()
        with session_scope() as db:
            user = users.get_user(db, user_id)
            p = user.profile
            profile = {"diet": p.diet, "allergens": list(p.allergens or []), "city": p.city, "budget": p.budget,
                       "address": f"{p.address_text}, {p.city}", "first_name": users.first_name(p.name)}
            mem = memory.usual_order(db, user)
            chat = db.get(ChatSession, session_id) if session_id else None
            if session_id and (chat is None or chat.user_id != user_id):
                raise NotFound("Chat session not found", code="SESSION_NOT_FOUND")
            if chat is None:
                chat = ChatSession(user_id=user_id, messages=[], state={})
                db.add(chat)
                db.flush()
            sid, history, state = chat.id, list(chat.messages or []), dict(chat.state or {})
        emit({"type": "session", "session_id": sid})

        gate = ConsentGate(state, s.high_value_threshold)
        decision = gate.on_user_message(text)
        # remembered for the whole chat, and recorded even when the gate answers instead of the brain
        state["avoid"] = sorted(set(state.get("avoid", [])) | set(stated_allergens(text)))
        profile["allergens"] = sorted(set(profile["allergens"]) | set(state["avoid"]))
        tools = ToolGateway(user_id, gate, emit, tuple(state["avoid"]))
        turn = Turn(user_id=user_id, text=text, profile=profile, state=state, history=history, tools=tools, emit=emit,
                    memory=mem, consent_granted=decision.kind == "granted")

        brain_name = self.brain.name
        reply: str
        streamed = False
        if decision.kind in ("ask_again", "declined"):
            reply, brain_name = decision.message, "gate"
            if decision.kind == "ask_again":
                emit({"type": "confirmation", "preview": None, "stage": 2})  # UI shows yes/no again
        elif decision.kind == "granted":
            # A plain "yes" leaves nothing to interpret: place exactly what was shown. A model could call
            # preview_order again here, which retires the confirmation the user just approved.
            reply, brain_name = RuleBrain().run(turn), "gate"
        else:
            try:
                reply = self.brain.run(turn)
                streamed = bool(getattr(self.brain, "streams", False))
            except Exception as e:
                if self.fallback is None or self.brain is self.fallback:
                    raise
                log.warning("primary brain failed (%s); falling back to rule engine", e)
                emit({"type": "notice", "text": "My language model is unavailable, so I'm using my basic engine."})
                brain_name = self.fallback.name
                streamed = False
                reply = self.fallback.run(turn)

        # the preview is ALWAYS rendered by code, from the real server data (M4)
        preview = tools.preview_this_turn
        if preview:
            block = render_preview(preview)
            reply = f"{reply}\n\n{block}".strip()
            if streamed:
                emit({"type": "delta", "text": "\n\n" + block})
            emit({"type": "confirmation", "preview": preview})
        if not streamed:
            for chunk in _chunks(reply):
                emit({"type": "delta", "text": chunk})
        emit({"type": "message", "text": reply})
        if preview:
            gate.mark_shown()  # only now may the user's next "yes" count as consent

        try:
            emit({"type": "cart", "cart": tools.peek_cart()})
        except Exception:  # pragma: no cover
            log.exception("cart refresh failed")

        history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
        with session_scope() as db:
            row = db.get(ChatSession, sid)
            row.messages, row.state = history[-MAX_HISTORY:], _jsonable(state)
        u = turn.usage
        cost = (u["prompt_tokens"] * s.llm_price_in_per_mtok + u["completion_tokens"] * s.llm_price_out_per_mtok) / 1e6
        emit({"type": "done", "brain": brain_name, "tool_calls": len(tools.calls), "latency_ms": round((time.perf_counter() - started) * 1000),
              "usage": u, "cost_usd": round(cost, 6), "calls": tools.calls})


def _chunks(text: str, n: int = 4):
    words = text.split(" ")
    for i in range(0, len(words), n):
        yield " ".join(words[i : i + n]) + (" " if i + n < len(words) else "")


def _jsonable(state: dict) -> dict:
    import json

    return json.loads(json.dumps(state, default=str))
