"""Host-side consent gate (M4/M5): the user's "yes" is detected in CODE, never by the model.

The model cannot place an order unless this gate has seen an affirmative user message AFTER a preview
was actually shown, and for totals above the high-value threshold, a second one. place_order calls are
rewritten by the gate (confirmation id forced to the one the user saw, confirm_high_value derived from
the gate state), so a prompt-injected or hallucinating model has no path to an unconfirmed order."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .hinglish import romanise

# The WHOLE message must be a yes. "ok what else do you have?" starts like one but is not consent.
_YES = (
    r"(?:yes|yeah|yep|yup|y|sure|ok|okay|confirm(?:ed)?(?: (?:it|the order|my order))?|go ahead|proceed|do it|please do|"
    r"place (?:it|the order|my order|order)|order it|looks good|sounds good|that'?s right|correct|"
    r"haan(?: ji)?|han ji|ji haan|ha|theek hai|thik hai|kar do|order kar do|mangwa do)"
)
_AFFIRM = re.compile(rf"(?:please )?{_YES}(?: (?:{_YES}|please|thanks|thank you|now))*", re.I)
_NEGATIVE = re.compile(r"^\s*(no|nope|nah|cancel|stop|don'?t|do not|never mind|nevermind|not now|nahi|nahin|mat karo|rehne do)\b", re.I)


def is_affirmative(text: str) -> bool:
    t = romanise(text).strip().replace("\u2019", "'")
    if "?" in t:
        return False
    words = " ".join(re.sub(r"[,.!]+", " ", t).split())
    return bool(_AFFIRM.fullmatch(words)) and words.lower() != "ha ha"


def is_negative(text: str) -> bool:
    return bool(_NEGATIVE.match(romanise(text)))


@dataclass
class GateResult:
    kind: str  # none | ask_again | granted | declined
    message: str = ""


class ConsentGate:
    def __init__(self, state: dict, threshold: int):
        self.state = state
        self.threshold = threshold
        state.setdefault("pending", None)
        state["granted"] = None  # a grant never survives past the turn that produced it

    # -- lifecycle -----------------------------------------------------------------
    def on_preview(self, preview: dict) -> None:
        self.state["pending"] = {
            "confirmation_id": preview["confirmation_id"], "total": preview["total"],
            "high_value": bool(preview["requires_high_value_confirmation"]), "shown": False, "stage": 0,
        }

    def mark_shown(self) -> None:
        if self.state["pending"]:
            self.state["pending"]["shown"] = True

    def on_user_message(self, text: str) -> GateResult:
        p = self.state["pending"]
        if not p or not p["shown"]:
            return GateResult("none")
        if is_affirmative(text):
            if p["high_value"] and p["stage"] == 0:
                p["stage"] = 1
                return GateResult(
                    "ask_again",
                    f"⚠️ This order totals **₹{p['total']}**, which is above ₹{self.threshold}. "
                    "To be safe I need you to confirm once more. Shall I place it? (yes / no)",
                )
            self.state["granted"] = {"confirmation_id": p["confirmation_id"], "high_value_ok": p["high_value"]}
            return GateResult("granted")
        if is_negative(text):
            self.state["pending"] = None
            return GateResult("declined", "No problem, I have not placed anything. Your cart is unchanged. What would you like to change?")
        p["stage"] = 0  # any other message resets a half-finished high-value confirmation
        return GateResult("none")

    # -- enforcement on tool calls ------------------------------------------------
    def authorize(self, name: str, args: dict) -> tuple[dict | None, str | None]:
        """Returns (possibly rewritten args, error). Only place_order is gated."""
        if name != "place_order":
            return args, None
        g = self.state.get("granted")
        if not g:
            return None, (
                "USER_CONSENT_REQUIRED: the user has not explicitly confirmed the previewed order in this turn. "
                "Show the preview and ask for 'yes' instead."
            )
        return {"confirmation_id": g["confirmation_id"], "confirm_high_value": bool(g["high_value_ok"])}, None

    def on_placed(self) -> None:
        self.state["pending"] = None
        self.state["granted"] = None
