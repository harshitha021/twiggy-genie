"""Natural-language understanding for the deterministic engine: small, explicit, testable rules.
(The LLM brain does its own understanding; this powers the no-API-key mode and reproducible evals.)"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from sqlalchemy import select

from ..db import session_scope
from ..models import Dish
from ..safety import ALLERGENS, normalize_allergen
from .hinglish import to_english

NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12, "dozen": 12, "couple": 2,
}
CUISINES = {
    "chinese": "Chinese", "biryani": "Biryani", "south indian": "South Indian", "dosa": "South Indian",
    "idli": "South Indian", "north indian": "North Indian", "street food": "Street Food", "chaat": "Street Food",
    "healthy": "Healthy", "salad": "Healthy", "seafood": "Seafood", "fish": "Seafood",
    "dessert": "Desserts", "desserts": "Desserts", "sweet": "Desserts", "sweets": "Desserts",
}
MEALS = ("breakfast", "lunch", "dinner", "snack", "snacks", "supper", "brunch")
GENERIC = {
    "something", "anything", "food", "meal", "nice", "good", "great", "tasty", "surprise", "me", "order", "get", "want",
    "like", "please", "some", "a", "an", "the", "i", "to", "for", "my", "of", "it", "whatever",
    "recommend", "they", "them", "is", "am", "and", "or", "with", "no", "in", "under", "that", "arrives", "within",
    "veg", "vegetarian", "jain", "non", "nonveg", "free", "allergic", "at", "from", "need", "would", "can", "you",
    "have", "give", "bring", "send", "something.", "dish", "dishes", "items", "office", "today", "now", "tonight",
}
_DISH_STOP = {"veg", "special", "regular", "large", "combo", "the", "coastal"}

OTHER_RESTAURANT = re.compile(r"\b(?:another|(?:an)?other|different|separate|second) (?:restaurant|place)s?\b", re.I)

_NUM = r"(\d+|" + "|".join(NUMBER_WORDS) + r")"


def _stem(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))]


def to_int(s: str) -> int | None:
    s = s.lower()
    return int(s) if s.isdigit() else NUMBER_WORDS.get(s)


@lru_cache(maxsize=4)
def dish_vocabulary(_cache_key: int = 0) -> tuple[tuple[frozenset[str], str], ...]:
    """(token-set, display) for each distinct base dish name in the catalogue."""
    with session_scope() as s:
        names = sorted(set(s.scalars(select(Dish.base_name))))
    return tuple((frozenset(tokens(n)), n) for n in names)


def reset_vocabulary_cache() -> None:
    dish_vocabulary.cache_clear()


@dataclass
class Parsed:
    text: str
    intent: str = "ORDER"
    qty: int | None = None
    max_total: int | None = None
    max_eta: int | None = None
    spice: str | None = None  # spicy | very_spicy | mild | less | more
    dish_query: str | None = None
    swap_to: str | None = None
    target_term: str | None = None
    cuisine: str | None = None
    meal: str | None = None
    light: bool = False
    veg_only: bool = False
    exclude_allergens: list[str] = field(default_factory=list)
    restaurant_name: str | None = None
    keep_cart: bool = False  # "also add ...": add to the cart instead of starting a new one
    other_restaurant: bool = False  # "... from another restaurant"

    @property
    def actionable(self) -> bool:
        return bool(
            self.dish_query or self.cuisine or self.meal or self.light or self.spice or self.max_total
            or self.max_eta or self.exclude_allergens or self.restaurant_name or self.veg_only
        )


def _find_allergens(t: str) -> tuple[list[str], str]:
    """Allergens the user mentions avoiding, plus the text with those phrases blanked out (so that
    'no peanuts' is never mistaken for a request for 'Peanut Chikki')."""
    found: list[str] = []
    cleaned = t
    patterns = [
        r"(?:\bno\b|without|free of|allergic to|allergy to|allergies to|avoid|exclude|can'?t eat|cannot eat)\s+([a-z_ ,/&\-]+?)(?=$|[.;!?]|\b(?:i am|i'm|under|below|that|which|please|and i|but|for|in|within|arrives)\b)",
        r"\b([a-z_]+)[- ]free\b",
        r"\b((?:tree[ -])?[a-z_]+) (?:allergy|intolerance|intolerant)\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, t):
            for w in re.split(r"[,/&]|\band\b|\bor\b", m.group(1)):
                # "peanuts today", "any dairy": try the whole phrase, then its first words
                words = [x for x in w.split() if x not in ("any", "added", "a", "an", "the")]
                for cand in (" ".join(words), " ".join(words[:2]), words[0] if words else ""):
                    try:
                        a = normalize_allergen(cand)
                    except ValueError:
                        continue
                    # plain "nuts" usually includes peanuts: block both
                    for hit in ([a, "peanut"] if cand in ("nut", "nuts") else [a]):
                        if hit not in found:
                            found.append(hit)
                    cleaned = cleaned.replace(m.group(0), " ")
                    break
    return found, cleaned


def _find_dish_query(t: str) -> str | None:
    """Longest 1-3 word window whose tokens all occur in one catalogue dish name."""
    vocab = dish_vocabulary()
    toks = [x for x in tokens(t)]
    for n in (3, 2, 1):
        for i in range(len(toks) - n + 1):
            win = toks[i : i + n]
            if any(w in GENERIC or w.isdigit() for w in win):
                continue
            if n == 1 and (win[0] in _DISH_STOP or win[0] in CUISINES):
                continue
            wset = set(win)
            if any(wset <= names for names, _ in vocab):
                return " ".join(win)
    return None


def stated_allergens(text: str) -> list[str]:
    """Allergens the user says to avoid, in any message (order, swap, "no", ...)."""
    return _find_allergens(to_english(text).lower().replace("\u2019", "'"))[0]


def parse(text: str) -> Parsed:
    raw = to_english(text.strip())
    t = raw.lower().replace("’", "'")
    p = Parsed(text=raw)

    # ---- numbers that are not quantities ------------------------------------------------
    m = re.search(r"(?:under|below|within|less than|upto|up to|max(?:imum)?|budget(?: of)?|<)\s*(?:rs\.?|₹|inr)?\s*(\d+)(?!\s*(?:min|hour))", t)
    if m:
        p.max_total = int(m.group(1))
    elif (m := re.search(r"(?:₹|rs\.?|inr)\s*(\d+)", t)):
        p.max_total = int(m.group(1))
    if (m := re.search(r"(?:in|within|under|less than)\s*(\d+)\s*(?:min|mins|minutes)\b", t)):
        p.max_eta = int(m.group(1))
        if p.max_total == p.max_eta and not re.search(r"₹|rs|budget", t):
            p.max_total = None
    stripped = re.sub(r"(?:under|below|within|less than|upto|up to|max(?:imum)?|budget(?: of)?|in|<)\s*(?:rs\.?|₹|inr)?\s*\d+\s*(?:min\w*)?", " ", t)
    stripped = re.sub(r"(?:₹|rs\.?|inr)\s*\d+", " ", stripped)

    # ---- intent --------------------------------------------------------------------------
    if re.fullmatch(r"(hi|hello|hey|namaste|hola|good (morning|afternoon|evening))[ !.]*", t):
        p.intent = "GREETING"
        return p
    if re.fullmatch(r"(thanks|thank you|thx|ty|great thanks|cool)[ !.]*", t):
        p.intent = "THANKS"
        return p
    if re.search(r"\b(track|where(?:'s| is) my|status of my|order status|how long)\b", t):
        p.intent = "TRACK"
        return p
    if re.search(r"\bcancel\b.*\borders?\b|\bcancel (it|that)\b.*\b(placed|order)\b", t) and "cart" not in t:
        p.intent = "CANCEL"
        return p
    if re.search(r"\b(clear|empty|reset)\b.*\bcart\b", t):
        p.intent = "CLEAR_CART"
        return p
    if re.search(r"\b(show|view|see|what'?s in|what is in|check)\b.*\b(cart|basket)\b|^(my )?cart\??$", t):
        p.intent = "SHOW_CART"
        return p
    if re.search(r"\b(usual|same as (last|before)|reorder|re-order|order again|same again)\b", t):
        p.intent = "USUAL"
        m = re.search(r"\b(?:from|at)\s+([A-Za-z][\w' ]*)", raw)
        p.restaurant_name = m.group(1).strip() if m else None
        return p
    if re.search(r"\b(checkout|check out|place (?:the |my )?order|that'?s all|that is all|i'?m done)\b", t):
        p.intent = "CHECKOUT"
        return p
    if (m := re.search(r"\b(?:swap|replace|switch|change)\s+(?:the\s+|my\s+)?(.+?)\s+(?:for|with|to|into)\s+(.+)", t)) or (
        m := re.search(r"\b(.+?)\s+instead of\s+(?:the\s+)?(.+)", t)
    ):
        p.intent = "SWAP"
        if "instead of" in t:
            p.swap_to, p.target_term = m.group(1), m.group(2)
        else:
            p.target_term, p.swap_to = m.group(1), m.group(2)
        _spice(t, p)
        if (q := _find_dish_query(p.swap_to or "")):
            p.swap_to = q
        elif re.search(r"\b(less|more|mild|spic|hot)", p.swap_to or ""):
            p.swap_to = None
        return p
    if re.search(r"\bmake (?:it|that|this|them)\b|\b(?:change|set|update) (?:the )?(?:quantity|qty)\b|\bmake (?:the )?\w+ (?:" + _NUM + r")\b", t) and not re.search(r"\bmake me\b", t):
        p.intent = "SET_QTY"
        qm = re.search(r"\b" + _NUM + r"\b(?!\s*(?:min|minutes))", re.sub(r"\bmake (it|that|this|them)\b", "", t))
        p.qty = to_int(qm.group(1)) if qm else None
        p.target_term = _find_dish_query(t)
        return p
    if (m := re.search(r"\badd\s+" + _NUM + r"\s+more\b", t)) or re.search(r"\b(one|1) more\b|\banother\b(?! (?:restaurant|place))", t):
        p.intent = "ADD_MORE"
        p.qty = to_int(m.group(1)) if m else 1
        p.target_term = _find_dish_query(t)
        return p
    if re.search(r"\b(remove|take out|drop|delete|without the)\b", t) and re.search(r"\b(from (my )?cart|remove|take out|drop|delete)\b", t):
        p.intent = "REMOVE"
        p.target_term = _find_dish_query(t)
        return p
    if re.fullmatch(r"(yes|no|ok|okay|yeah|yep|sure|nope)[ !.]*", t):
        p.intent = "BARE_REPLY"
        return p

    # ---- ORDER / search -------------------------------------------------------------------
    p.intent = "ORDER"
    p.keep_cart = bool(re.search(r"\b(also|too|as well|add|plus|along with)\b", t))
    p.other_restaurant = bool(OTHER_RESTAURANT.search(t))
    _spice(t, p)
    p.exclude_allergens, t_clean = _find_allergens(t)
    p.dish_query = _find_dish_query(t_clean)
    for k in sorted(CUISINES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(k) + r"\b", t):
            p.cuisine = CUISINES[k]
            break
    # 'chicken biryani' is a dish, not just the Biryani cuisine; keep both, the dish filter is stricter
    p.meal = next((m_ for m_ in MEALS if re.search(r"\b" + m_ + r"\b", t)), None)
    p.light = bool(re.search(r"\blight\b|\bhealthy\b", t))
    p.veg_only = bool(re.search(r"\b(vegetarian|veg only|pure veg|veggie)\b", t)) or bool(re.search(r"\bi(?: am|'m) veg\b", t))
    if re.search(r"non[- ]?veg", t):
        p.veg_only = False
    if (m := re.search(r"\bfor\s+" + _NUM + r"\b(?!\s*(?:min|minutes|rupees))", stripped)):
        p.qty = to_int(m.group(1))
    elif (m := re.search(r"\b(\d+)\s+(?!min)\w", stripped)):
        p.qty = int(m.group(1))
    elif (m := re.search(r"\b(two|three|four|five|six|seven|eight|nine|ten|twelve|dozen)\b", stripped)):
        p.qty = to_int(m.group(1))
    if re.search(r"\bfor (the )?(office|team|party|everyone|family|group)\b", t) and p.qty is None:
        p.qty = None  # headcount unknown; handled as a single portion unless a number is given
    if (m := re.search(r"\b(?:from|at)\s+((?:[A-Z][\w'&]*\s?)+\d*)", raw)):
        p.restaurant_name = m.group(1).strip().rstrip(",")
    return p


def parse_items(text: str) -> list[Parsed]:
    """'biryani from X and two gulab jamuns' -> one Parsed per dish. Fewer than two dishes => [].

    Limits said once apply to every dish. A price cap said once covers the whole request, so it is shared out."""
    text = to_english(text)
    whole = parse(text)
    if whole.intent != "ORDER":
        return []
    cleaned = _find_allergens(text.lower().replace("’", "'"))[1]  # 'no dairy and egg' is not two dishes
    parts = []
    for chunk in re.split(r"\s*(?:,|;|\+|&|\band\b|\bplus\b|\balong with\b)\s*", text, flags=re.I):
        if not chunk or chunk.lower().replace("’", "'") not in cleaned:
            continue
        p = parse(chunk)
        if p.intent == "ORDER" and (p.dish_query or p.cuisine or p.restaurant_name):
            parts.append(p)
    if len(parts) < 2:
        return []
    caps = [p.max_total for p in parts if p.max_total]
    if whole.max_total and len(caps) <= 1:
        for p in parts:
            p.max_total = max(1, whole.max_total // len(parts))
    for p in parts:
        p.max_eta = p.max_eta or whole.max_eta
        p.veg_only = p.veg_only or whole.veg_only
        p.exclude_allergens = whole.exclude_allergens
        p.keep_cart, p.other_restaurant = whole.keep_cart, whole.other_restaurant
    return parts


def _spice(t: str, p: Parsed) -> None:
    if re.search(r"\b(less|lesser|low|lower|milder|mild|not (?:too |very )?spicy|no spice|bland)\b", t) and re.search(r"spic|mild|hot", t):
        p.spice = "less" if re.search(r"\bless|\bmilder|\blower", t) else "mild"
    elif re.search(r"\b(more spicy|spicier|hotter|extra spicy)\b", t):
        p.spice = "more"
    elif re.search(r"\b(very spicy|super spicy|fiery|extra hot)\b", t):
        p.spice = "very_spicy"
    elif re.search(r"\b(spicy|hot|fiery|chatpata)\b", t):
        p.spice = "spicy"


__all__ = ["parse", "parse_items", "Parsed", "ALLERGENS", "reset_vocabulary_cache", "tokens"]
