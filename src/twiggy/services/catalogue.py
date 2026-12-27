"""Restaurant search and menus. Every dish is annotated with safe_for_you from the shared guardrails."""
from __future__ import annotations

import re
from collections import defaultdict
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import NotFound, ValidationFailed
from ..geo import haversine_km, travel_minutes
from ..models import Dish, Restaurant, User
from ..safety import VEG_TYPES_BY_DIET, check_dish, normalize_allergens, sanitize_untrusted
from ..schemas import AppliedProfile, DishOut, GetMenuIn, GetMenuOut, RestaurantOut, SearchRestaurantsIn, SearchRestaurantsOut

MAX_DISHES_PER_RESTAURANT = 5

# allergens the user mentioned in the current chat, on top of the profile ones (set by the Genie gateway)
chat_allergens: ContextVar[tuple[str, ...]] = ContextVar("chat_allergens", default=())


@dataclass(frozen=True)
class Ctx:
    """What the catalogue needs to know about the user."""

    diet: str
    allergens: tuple[str, ...]
    lat: float
    lng: float
    city: str
    budget: int | None

    def profile_out(self) -> AppliedProfile:
        return AppliedProfile(diet=self.diet, allergens=list(self.allergens), budget=self.budget)

    @classmethod
    def of(cls, user: User) -> "Ctx":
        p = user.profile
        allergens = tuple(sorted(set(p.allergens or ()) | set(chat_allergens.get())))
        return cls(p.diet, allergens, p.lat, p.lng, p.city, p.budget)


def travel_for(ctx: Ctx, r: Restaurant) -> tuple[float, int]:
    km = haversine_km(ctx.lat, ctx.lng, r.lat, r.lng)
    return round(km, 2), travel_minutes(km)


def dish_out(d: Dish, ctx: Ctx, travel_min: int, extra_allergens: tuple[str, ...] = ()) -> DishOut:
    violations = check_dish(ctx.diet, sorted(set(ctx.allergens) | set(extra_allergens)), d)
    name, _ = sanitize_untrusted(d.name)
    return DishOut(
        id=d.id, restaurant_id=d.restaurant_id, name=name or d.base_name, veg_type=d.veg_type,
        jain_friendly=d.jain_friendly, spice_level=d.spice_level, allergens=list(d.allergens or []), price=d.price,
        prep_minutes=d.prep_minutes, rating=d.rating, eta_minutes=d.prep_minutes + travel_min,
        safe_for_you=not violations, safety_notes=[f"{d.base_name} {v.message}" for v in violations],
    )


def restaurant_out(r: Restaurant, ctx: Ctx, dishes: list[DishOut]) -> RestaurantOut:
    km, tmin = travel_for(ctx, r)
    desc, flagged = sanitize_untrusted(r.description)
    name, _ = sanitize_untrusted(r.name)
    prep = min((d.prep_minutes for d in dishes), default=0)
    return RestaurantOut(
        id=r.id, name=name or r.id, city=r.city, cuisine=r.cuisine, description=desc, description_flagged=flagged,
        rating=r.rating, is_open=r.is_open, open_hours=r.open_hours, price_band=r.price_band, distance_km=km,
        travel_minutes=tmin, eta_minutes=tmin + prep, matching_dishes=dishes,
    )


def _stem(tok: str) -> str:
    return tok[:-1] if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss") else tok


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower())]


def search_restaurants(session: Session, user: User, inp: SearchRestaurantsIn, ctx: Ctx | None = None) -> SearchRestaurantsOut:
    ctx = ctx or Ctx.of(user)
    city = inp.city or ctx.city
    if city.strip().lower() != ctx.city.lower():
        raise ValidationFailed(
            f"You deliver to {ctx.city}; Twiggy only delivers within your profile city. Update your profile to change city.",
            code="CITY_MISMATCH",
        )
    try:
        extra = tuple(normalize_allergens(inp.exclude_allergens))
    except ValueError as e:
        raise ValidationFailed(str(e)) from e

    rq = select(Restaurant).where(Restaurant.city == ctx.city)
    if inp.cuisine:
        rq = rq.where(Restaurant.cuisine.ilike(inp.cuisine.strip()))
    if inp.min_rating is not None:
        rq = rq.where(Restaurant.rating >= inp.min_rating)
    restaurants = {r.id: r for r in session.scalars(rq)}
    ntoks = _tokens(inp.restaurant_name) if inp.restaurant_name else []
    if ntoks:
        restaurants = {k: r for k, r in restaurants.items() if all(t in set(_tokens(r.name)) for t in ntoks)}
    notes: list[str] = []
    if inp.cuisine and not restaurants:
        notes.append(f"No restaurants with cuisine '{inp.cuisine}' in {ctx.city}.")
    closed_hidden = 0
    if not inp.include_closed:
        closed_hidden = sum(1 for r in restaurants.values() if not r.is_open)
        restaurants = {k: r for k, r in restaurants.items() if r.is_open}
    if not restaurants:
        return SearchRestaurantsOut(city=ctx.city, applied_profile=ctx.profile_out(), count=0, restaurants=[], notes=notes)

    dq = select(Dish).where(Dish.restaurant_id.in_(restaurants))
    if inp.max_price is not None:
        dq = dq.where(Dish.price <= inp.max_price)
    if inp.min_spice is not None:
        dq = dq.where(Dish.spice_level >= inp.min_spice)
    if inp.max_spice is not None:
        dq = dq.where(Dish.spice_level <= inp.max_spice)
    if inp.veg_only:
        dq = dq.where(Dish.veg_type == "veg")
    dishes = list(session.scalars(dq))

    qtoks = _tokens(inp.query) if inp.query else []
    rest_tokens = {rid: set(_tokens(r.name)) for rid, r in restaurants.items()}
    travel = {rid: travel_for(ctx, r) for rid, r in restaurants.items()}

    kept: dict[str, list[tuple[Dish, DishOut]]] = defaultdict(list)
    unsafe_removed = 0
    for d in dishes:
        if qtoks:
            # ALL words must be in the dish name (never split across dish + restaurant: 'chicken biryani' must not
            # match 'Butter Chicken' at 'Biryani Corner'), or ALL in the restaurant name (the query was a place).
            if not (all(t in set(_tokens(d.name)) for t in qtoks) or all(t in rest_tokens[d.restaurant_id] for t in qtoks)):
                continue
        out = dish_out(d, ctx, travel[d.restaurant_id][1], extra)
        if inp.max_eta_minutes is not None and out.eta_minutes > inp.max_eta_minutes:
            continue
        if not out.safe_for_you and not inp.include_unsafe:
            unsafe_removed += 1
            continue
        kept[d.restaurant_id].append((d, out))

    results: list[tuple[tuple, RestaurantOut]] = []
    for rid, pairs in kept.items():
        # collapse size variants (Regular/Large/...): keep the cheapest, safest, best-rated per base dish
        best: dict[str, tuple[Dish, DishOut]] = {}
        for d, o in pairs:
            cur = best.get(d.base_name)
            if cur is None or (not o.safe_for_you, o.price, -o.rating) < (not cur[1].safe_for_you, cur[1].price, -cur[1].rating):
                best[d.base_name] = (d, o)
        ranked = sorted(best.values(), key=lambda p: (not p[1].safe_for_you, -p[1].rating, p[1].price))
        top = [o for _, o in ranked[:MAX_DISHES_PER_RESTAURANT]]
        r = restaurants[rid]
        ro = restaurant_out(r, ctx, top)
        results.append(((-r.rating, -(top[0].rating if top else 0), ro.eta_minutes), ro))
    results.sort(key=lambda t: t[0])
    out = [ro for _, ro in results[: inp.limit]]

    if not out:
        if unsafe_removed:
            notes.append(
                f"{unsafe_removed} matching dish(es) were hidden because they conflict with your diet/allergens."
            )
        if closed_hidden:
            notes.append(f"{closed_hidden} closed restaurant(s) in {ctx.city} were excluded.")
    return SearchRestaurantsOut(city=ctx.city, applied_profile=ctx.profile_out(), count=len(out), restaurants=out, notes=notes)


def get_menu(session: Session, user: User, inp: GetMenuIn) -> GetMenuOut:
    ctx = Ctx.of(user)
    r = session.get(Restaurant, inp.restaurant_id)
    if not r:
        raise NotFound(f"Restaurant {inp.restaurant_id} not found", code="RESTAURANT_NOT_FOUND")
    _, tmin = travel_for(ctx, r)
    dishes = list(session.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)))
    outs = [dish_out(d, ctx, tmin) for d in dishes]
    unsafe = sum(1 for o in outs if not o.safe_for_you)
    if inp.only_safe:
        outs = [o for o in outs if o.safe_for_you]
    return GetMenuOut(restaurant=restaurant_out(r, ctx, []), dishes=outs, unsafe_count=unsafe)


def allowed_veg_types(diet: str) -> set[str]:
    return set(VEG_TYPES_BY_DIET[diet])
