"""Tool gateway for the agent: same tools as the MCP server, plus the consent gate, metrics and trace events."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from ..errors import DomainError
from ..services.catalogue import chat_allergens
from ..tools import TOOLS, call_tool
from .consent import ConsentGate
from .format import render_cart  # noqa: F401  (re-exported for brains)


@dataclass
class ToolResult:
    ok: bool
    data: dict = field(default_factory=dict)
    error: dict | None = None

    def get(self, key, default=None):
        return self.data.get(key, default)


class ToolGateway:
    def __init__(self, user_id: str, gate: ConsentGate, emit: Callable[[dict], None], avoid: tuple[str, ...] = ()):
        self.user_id, self.gate, self.emit = user_id, gate, emit
        self.avoid = avoid
        self.calls: list[dict] = []
        self.preview_this_turn: dict | None = None
        self._n = 0

    def call(self, name: str, args: dict | None = None) -> ToolResult:
        args = dict(args or {})
        self._n += 1
        cid = f"call_{self._n}"
        self.emit({"type": "tool_call", "id": cid, "name": name, "args": args})
        started = time.perf_counter()
        rewritten, blocked = self.gate.authorize(name, args)
        if blocked:
            res = ToolResult(False, error={"code": "USER_CONSENT_REQUIRED", "message": blocked})
        else:
            try:
                res = ToolResult(True, self._run(name, rewritten))
            except DomainError as e:
                res = ToolResult(False, error=e.to_dict())
        ms = round((time.perf_counter() - started) * 1000, 1)
        self.calls.append({"name": name, "args": args, "ok": res.ok, "ms": ms, "error": (res.error or {}).get("code")})
        if res.ok and name == "preview_order":
            self.gate.on_preview(res.data)
            self.preview_this_turn = res.data
        if res.ok and name == "place_order":
            self.gate.on_placed()
        self.emit({"type": "tool_result", "id": cid, "name": name, "ok": res.ok, "data": res.data, "error": res.error, "ms": ms})
        return res

    def peek_cart(self) -> dict:
        """Uncounted read used to refresh the UI cart panel."""
        return self._run("view_cart", {})

    def _run(self, name: str, args: dict | None) -> dict:
        token = chat_allergens.set(self.avoid)
        try:
            return call_tool(name, self.user_id, args).model_dump(mode="json")
        finally:
            chat_allergens.reset(token)


TOOL_NAMES = tuple(TOOLS)
