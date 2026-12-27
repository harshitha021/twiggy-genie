"""Idempotent seeding from the official dataset. Ids (R001.., D0001..) are preserved verbatim."""
from __future__ import annotations

import json
import logging
import re
import statistics

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Base, Dish, Restaurant
from .db import get_engine, session_scope

log = logging.getLogger(__name__)
_VARIANT = re.compile(r"\s*\((Regular|Large|Special|Combo)\)\s*$")


def base_name(name: str) -> str:
    return _VARIANT.sub("", name).strip()


def create_schema() -> None:
    Base.metadata.create_all(get_engine())


def seed_catalogue(session: Session | None = None) -> dict[str, int]:
    """Load restaurants + dishes if the catalogue is empty. Safe to call on every boot."""
    if session is None:
        with session_scope() as s:
            return seed_catalogue(s)
    if session.scalar(select(func.count()).select_from(Restaurant)):
        return {"restaurants": 0, "dishes": 0}
    data = get_settings().data_dir
    restaurants = json.loads((data / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((data / "dishes.json").read_text(encoding="utf-8"))
    session.add_all(
        Restaurant(
            id=r["id"], name=r["name"], city=r["city"], cuisine=r["cuisine"], description=r.get("description", ""),
            lat=float(r["lat"]), lng=float(r["lng"]), rating=float(r["rating"]), open_hours=r["open_hours"],
            is_open=bool(r["is_open"]), price_band=int(r["price_band"]),
        )
        for r in restaurants
    )
    session.flush()
    session.add_all(
        Dish(
            id=d["id"], restaurant_id=d["restaurant_id"], name=d["name"], base_name=base_name(d["name"]),
            veg_type=d["veg_type"], jain_friendly=bool(d["jain_friendly"]), spice_level=int(d["spice_level"]),
            allergens=sorted(d.get("allergens") or []), price=int(d["price"]), prep_minutes=int(d["prep_minutes"]),
            rating=float(d["rating"]),
        )
        for d in dishes
    )
    log.info("seeded %d restaurants and %d dishes", len(restaurants), len(dishes))
    return {"restaurants": len(restaurants), "dishes": len(dishes)}


DEMO_PASSWORD = "Twiggy@2026"  # public on purpose: see "Test logins" in the README
DEMO_USERS = (
    # email, name, diet, allergens, city, budget, address
    ("veg@twiggy.test", "Asha", "veg", ["peanut"], "Bengaluru", 500, "12 MG Road"),
    ("jain@twiggy.test", "Jinal", "jain", [], "Mumbai", 400, "8 Marine Drive"),
    ("egg@twiggy.test", "Esha", "eggetarian", ["dairy"], "Delhi", 500, "5 Connaught Place"),
    ("nonveg@twiggy.test", "Rahul", "nonveg", ["shellfish"], "Chennai", 800, "21 Anna Salai"),
)


def seed_demo_users() -> int:
    """Create the README's test logins if they are missing. Existing accounts are never changed."""
    from .models import User
    from .schemas import ProfileIn
    from .services import users  # imported here: users imports this module

    created = 0
    with session_scope() as s:
        for email, name, diet, allergens, city, budget, address in DEMO_USERS:
            if s.scalar(select(User.id).where(User.email == email)):
                continue
            profile = ProfileIn(name=name, diet=diet, allergens=allergens, city=city, budget=budget, address_text=address)
            users.create_user(s, profile, email=email, password=DEMO_PASSWORD)
            created += 1
    return created


def city_centroid(session: Session, city: str) -> tuple[float, float] | None:
    rows = session.execute(select(Restaurant.lat, Restaurant.lng).where(Restaurant.city == city)).all()
    if not rows:
        return None
    return statistics.fmean(r[0] for r in rows), statistics.fmean(r[1] for r in rows)


def known_cities(session: Session) -> list[str]:
    return sorted(session.scalars(select(Restaurant.city).distinct()))
