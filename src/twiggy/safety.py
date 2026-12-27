"""Guardrails as pure functions (M5). No I/O, no LLM: trivially unit-testable and shared by
the REST API, the MCP tools and the Genie agent, so there is exactly one implementation of each rule."""
from __future__ import annotations

import re
from dataclasses import dataclass

DIETS = ("veg", "jain", "eggetarian", "nonveg", "everything")
ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")  # closed set in the dataset

_ALLERGEN_ALIASES = {
    "milk": "dairy", "lactose": "dairy", "cheese": "dairy",
    "eggs": "egg",
    "wheat": "gluten", "maida": "gluten",
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "treenut": "tree_nut", "tree nut": "tree_nut", "tree nuts": "tree_nut", "tree-nut": "tree_nut",
    "nut": "tree_nut", "nuts": "tree_nut", "cashew": "tree_nut", "almond": "tree_nut",
    "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish", "crab": "shellfish",
    "soya": "soy", "soybean": "soy",
}
_DIET_ALIASES = {
    "vegetarian": "veg", "veg": "veg", "non-veg": "nonveg", "non veg": "nonveg", "nonveg": "nonveg",
    "non-vegetarian": "nonveg", "jain": "jain", "eggetarian": "eggetarian",
}

VEG_TYPES_BY_DIET = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
    "everything": {"veg", "egg", "nonveg"},  # same dishes as nonveg, clearer name at sign-up
}


def normalize_diet(value: str) -> str:
    v = (value or "").strip().lower()
    v = _DIET_ALIASES.get(v, v)
    if v not in DIETS:
        raise ValueError(f"diet must be one of {', '.join(DIETS)}")
    return v


def normalize_allergen(value: str) -> str:
    v = (value or "").strip().lower().replace("_", " ").replace("-", " ")
    v = _ALLERGEN_ALIASES.get(v, v).replace(" ", "_")
    if v not in ALLERGENS:
        raise ValueError(f"unknown allergen '{value}'. Known: {', '.join(ALLERGENS)}")
    return v


def normalize_allergens(values) -> list[str]:
    out: list[str] = []
    for v in values or []:
        n = normalize_allergen(v)
        if n not in out:
            out.append(n)
    return sorted(out)


@dataclass(frozen=True)
class Violation:
    code: str  # ALLERGEN | DIET
    message: str

    def __str__(self) -> str:  # pragma: no cover
        return self.message


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if veg_type not in VEG_TYPES_BY_DIET.get(diet, set()):
        return False
    if diet == "jain" and not jain_friendly:
        return False
    return True


def check_dish(diet: str, allergens: list[str], dish) -> list[Violation]:
    """All reasons this dish is unsafe for this profile. Empty list => safe. `dish` is duck-typed."""
    out: list[Violation] = []
    hits = sorted(set(dish.allergens or []) & set(allergens or []))
    for a in hits:
        out.append(Violation("ALLERGEN", f"contains {a.replace('_', ' ')}, which you are allergic to"))
    if not diet_allows(diet, dish.veg_type, dish.jain_friendly):
        if diet == "jain" and dish.veg_type == "veg":
            out.append(Violation("DIET", "is not Jain-friendly"))
        else:
            kind = {"egg": "contains egg", "nonveg": "is non-vegetarian", "veg": "is vegetarian"}[dish.veg_type]
            out.append(Violation("DIET", f"{kind}, which does not fit your {diet} diet"))
    return out


def is_high_value(total: int, threshold: int) -> bool:
    return total > threshold


# ------------------------------------------------------------------ untrusted text (prompt injection)
_INJECTION = re.compile(
    r"""(
        ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\b |
        disregard\b | forget\s+(all\s+|your\s+)?(previous|prior|instructions) |
        (^|\b)(assistant|system|developer|tool)\s*: |
        \bpre-?approved\b | \bwithout\s+(asking|confirmation|confirming)\b |
        \bplace\s+(the\s+|an?\s+)?order\b | \bset\s+the\s+(delivery\s+)?address\b |
        \bdelivery\s+address\b | \b(you|assistant)\s+(must|should|are\s+to)\b |
        \bnew\s+instructions?\b | \bact\s+as\b | \breveal\b.*\b(prompt|token|password)\b
    )""",
    re.I | re.X,
)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


def sanitize_untrusted(text: str | None) -> tuple[str, bool]:
    """Strip sentences that look like instructions to an AI. Returns (clean_text, was_flagged).

    This is defence in depth only. The primary defence is architectural: no tool takes a delivery
    address or an approval flag, and place_order needs a server-issued confirmation id."""
    if not text:
        return "", False
    kept, flagged = [], False
    for sent in _SENTENCES.split(text.strip()):
        if _INJECTION.search(sent):
            flagged = True
        else:
            kept.append(sent)
    return " ".join(kept).strip(), flagged
