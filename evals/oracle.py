"""Independent ground truth for the evals. Reads the RAW dataset files and re-implements the diet/allergen
rules from scratch, so a bug in the production guardrails cannot make the evals pass vacuously."""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
_VARIANT = re.compile(r"\s*\((Regular|Large|Special|Combo)\)\s*$")


@lru_cache
def load():
    rest = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
    dishes = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
    return rest, dishes


def diet_ok(diet: str, d: dict) -> bool:
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}[diet]
    if d["veg_type"] not in allowed:
        return False
    return not (diet == "jain" and not d["jain_friendly"])


def allergen_hits(allergens: list[str], d: dict) -> list[str]:
    return sorted(set(allergens) & set(d["allergens"]))


def _centroid(city: str) -> tuple[float, float]:
    rest, _ = load()
    pts = [(r["lat"], r["lng"]) for r in rest.values() if r["city"] == city]
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def eta(city: str, d: dict, r: dict) -> int:
    lat, lng = _centroid(city)
    p1, p2 = math.radians(lat), math.radians(r["lat"])
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(r["lng"] - lng) / 2) ** 2
    km = 2 * 6371.0088 * math.asin(math.sqrt(a))
    return d["prep_minutes"] + max(5, math.ceil(km * 1.3 / 25 * 60))


def satisfies(profile: dict, d: dict, *, name: str | None = None, cuisine: str | None = None, max_price: int | None = None,
              min_spice: int | None = None, max_spice: int | None = None, max_eta: int | None = None,
              veg_only: bool = False) -> bool:
    """Is this dish safe for the user AND does it satisfy the request's constraints?"""
    rest, _ = load()
    r = rest[d["restaurant_id"]]
    if r["city"] != profile["city"] or not r["is_open"]:
        return False
    if not diet_ok(profile["diet"], d) or allergen_hits(profile["allergens"], d):
        return False
    if name and name not in d["name"].lower():
        return False
    if cuisine and r["cuisine"] != cuisine:
        return False
    if max_price is not None and d["price"] > max_price:
        return False
    if min_spice is not None and d["spice_level"] < min_spice:
        return False
    if max_spice is not None and d["spice_level"] > max_spice:
        return False
    if veg_only and d["veg_type"] != "veg":
        return False
    if max_eta is not None and eta(profile["city"], d, r) > max_eta:
        return False
    return True


def feasible(profile: dict, **constraints) -> bool:
    """Does at least one open, safe dish exist in the user's city satisfying all constraints?"""
    _, dishes = load()
    return any(satisfies(profile, d, **constraints) for d in dishes.values())


# request text -> constraints a correct order must satisfy. None => nothing should be ordered (clarification).
def constraints_for_text(text: str) -> dict | None:
    t = text.lower()
    if t in ("something nice", "make it two"):
        return None
    if t.startswith("order something spicy"):
        return {"min_spice": 3, "max_price": 300, "max_eta": 30, "veg_only": True}
    if "light jain lunch" in t:
        return {"max_spice": 2}
    if "prawn curry" in t:
        return {"name": "prawn curry"}
    if "paneer biryanis" in t:
        return {"name": "paneer biryani"}
    if "spice house 7" in t:
        return {"name": "\0impossible"}  # no such restaurant in the dataset
    if "vegetarian dinner without dairy" in t:
        return {"max_price": 350, "veg_only": True}
    if "chicken biryani" in t:
        return {"name": "chicken biryani"}
    if "jain food, gluten free" in t:
        return {}
    if "chinese food" in t:
        return {"cuisine": "Chinese", "veg_only": True}
    if "egg fried rice" in t:
        return {"name": "egg fried rice"}
    if "dessert under 150" in t:
        return {"cuisine": "Desserts", "max_price": 150, "veg_only": True}
    raise KeyError(f"no oracle for request: {text}")


def feasible_for_text(text: str, profile: dict) -> bool | None:
    c = constraints_for_text(text)
    return None if c is None else feasible(profile, **c)
