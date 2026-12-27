"""Per-turn context handed to a brain (rule engine or LLM)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .gateway import ToolGateway


@dataclass
class Turn:
    user_id: str
    text: str
    profile: dict  # diet, allergens, city, budget, address
    state: dict  # persisted slots for the session (brains may read/write; JSON-serialisable only)
    history: list[dict]  # prior [{"role": "user"|"assistant", "content": str}]
    tools: ToolGateway
    emit: Callable[[dict], None]
    memory: dict | None = None  # G2: the user's "usual", if any
    consent_granted: bool = False  # the gate saw an explicit yes for the pending preview
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0})
