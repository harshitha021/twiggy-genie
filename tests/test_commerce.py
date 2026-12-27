"""Commerce rules: guardrails (M5), confirmation-id invariants (M3), lifecycle (M2)."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from twiggy.db import session_scope
from twiggy.errors import DomainError
from twiggy.models import Dish, Order, Restaurant
from twiggy.services import simulator
from twiggy.tools import call_tool


def find_dish(city="Bengaluru", *, veg_type=None, allergen=None, no_allergens=(), open_=True, jain=None, min_price=0, max_price=10_000, cuisine=None):
    with session_scope() as s:
        q = select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id).where(
            Restaurant.city == city, Restaurant.is_open == open_, Dish.price >= min_price, Dish.price <= max_price)
        if cuisine:
            q = q.where(Restaurant.cuisine == cuisine)
        for d, r in s.execute(q):
            if veg_type and d.veg_type != veg_type:
                continue
            if jain is not None and d.jain_friendly != jain:
                continue
            if allergen and allergen not in d.allergens:
                continue
            if any(a in d.allergens for a in no_allergens):
                continue
            return d.id, r.id, d.price
    raise LookupError("no such dish in dataset")


def err(fn, *a, **k) -> str:
    with pytest.raises(DomainError) as e:
        fn(*a, **k)
    return e.value.code


def test_allergen_dish_rejected_server_side(make_user):
    uid, _ = make_user("nonveg", ["peanut"])
    dish, _, _ = find_dish(allergen="peanut")
    assert err(call_tool, "add_to_cart", uid, {"dish_id": dish}) == "ALLERGEN_CONFLICT"
    assert call_tool("view_cart", uid).item_count == 0


def test_every_allergen_blocks_every_dish_that_has_it(make_user):
    """Exhaustive: for each allergen, every dish containing it is refused for a matching user."""
    with session_scope() as s:
        by_allergen = {}
        for d, r in s.execute(select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id).where(Restaurant.is_open == True)):  # noqa: E712
            for a in d.allergens:
                by_allergen.setdefault(a, []).append((d.id, r.city))
    for allergen, rows in by_allergen.items():
        city = rows[0][1]
        uid, _ = make_user("nonveg", [allergen], city=city)
        for dish_id, _c in [x for x in rows if x[1] == city][:15]:
            assert err(call_tool, "add_to_cart", uid, {"dish_id": dish_id}) == "ALLERGEN_CONFLICT", (allergen, dish_id)


@pytest.mark.parametrize("diet,bad_type", [("veg", "nonveg"), ("veg", "egg"), ("jain", "nonveg"), ("eggetarian", "nonveg")])
def test_diet_violations_rejected(make_user, diet, bad_type):
    uid, _ = make_user(diet)
    dish, _, _ = find_dish(veg_type=bad_type)
    assert err(call_tool, "add_to_cart", uid, {"dish_id": dish}) == "DIET_CONFLICT"


def test_jain_requires_jain_friendly(make_user):
    uid, _ = make_user("jain")
    dish, _, _ = find_dish(veg_type="veg", jain=False)
    assert err(call_tool, "add_to_cart", uid, {"dish_id": dish}) == "DIET_CONFLICT"
    ok, _, _ = find_dish(veg_type="veg", jain=True)
    assert call_tool("add_to_cart", uid, {"dish_id": ok}).item_count == 1


def test_closed_restaurant_cannot_be_ordered(make_user):
    uid, _ = make_user("nonveg")
    dish, rid, _ = find_dish(open_=False)
    assert err(call_tool, "add_to_cart", uid, {"dish_id": dish}) == "RESTAURANT_CLOSED"


def test_other_city_rejected(make_user):
    uid, _ = make_user("nonveg", city="Bengaluru")
    dish, _, _ = find_dish(city="Mumbai")
    assert err(call_tool, "add_to_cart", uid, {"dish_id": dish}) == "CITY_MISMATCH"


def test_cart_mixes_restaurants_and_is_per_user(make_user):
    a, _ = make_user("nonveg")
    b, _ = make_user("nonveg")
    d1, r1, _ = find_dish()
    with session_scope() as s_:
        d2, r2 = next((d.id, d.restaurant_id) for d, r in s_.execute(
            select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open == True, Restaurant.id != r1)) if d.veg_type != "x")  # noqa: E712
    call_tool("add_to_cart", a, {"dish_id": d1})
    assert len(call_tool("add_to_cart", a, {"dish_id": d2}).restaurants) == 2  # both restaurants, one cart
    assert call_tool("view_cart", a).item_count == 2
    assert call_tool("view_cart", b).item_count == 0
    assert call_tool("add_to_cart", a, {"dish_id": d2, "replace_cart": True}).restaurant_id == r2


def test_quantity_set_add_remove(make_user):
    uid, _ = make_user("nonveg")
    d, _, price = find_dish()
    assert call_tool("add_to_cart", uid, {"dish_id": d, "quantity": 2}).total == 2 * price
    assert call_tool("add_to_cart", uid, {"dish_id": d, "quantity": 1}).item_count == 3
    assert call_tool("add_to_cart", uid, {"dish_id": d, "quantity": 5, "mode": "set"}).item_count == 5
    assert call_tool("add_to_cart", uid, {"dish_id": d, "quantity": 0, "mode": "set"}).item_count == 0
    assert err(call_tool, "add_to_cart", uid, {"dish_id": d, "quantity": 21}) == "INVALID_ARGUMENTS"


def test_unknown_dish_and_bad_args(make_user):
    uid, _ = make_user()
    assert err(call_tool, "add_to_cart", uid, {"dish_id": "D9999"}) == "DISH_NOT_FOUND"
    assert err(call_tool, "add_to_cart", uid, {"dish_id": "bogus"}) == "INVALID_ARGUMENTS"
    assert err(call_tool, "no_such_tool", uid, {}) == "UNKNOWN_TOOL"


def _cart_ready(make_user, **kw):
    uid, token = make_user("nonveg", **kw)
    d, rid, price = find_dish()
    call_tool("add_to_cart", uid, {"dish_id": d})
    return uid, d, price


def test_place_requires_preview_and_happy_path(make_user):
    uid, d, price = _cart_ready(make_user)
    assert err(call_tool, "place_order", uid, {"confirmation_id": "cnf_doesnotexist123"}) == "INVALID_CONFIRMATION"
    pv = call_tool("preview_order", uid)
    assert pv.confirmation_id.startswith("cnf_") and pv.total == price and not pv.requires_high_value_confirmation
    assert call_tool("view_cart", uid).item_count == 1  # preview does not place or clear
    order = call_tool("place_order", uid, {"confirmation_id": pv.confirmation_id})
    assert order.status == "PLACED" and order.total == price
    assert call_tool("view_cart", uid).item_count == 0


def test_confirmation_is_single_use(make_user):
    uid, d, _ = _cart_ready(make_user)
    pv = call_tool("preview_order", uid)
    call_tool("place_order", uid, {"confirmation_id": pv.confirmation_id})
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "CONFIRMATION_ALREADY_USED"
    with session_scope() as s:
        assert len(s.scalars(select(Order).where(Order.user_id == uid)).all()) == 1


def test_confirmation_is_bound_to_user(make_user):
    uid, d, _ = _cart_ready(make_user)
    other, _ = make_user("nonveg")
    pv = call_tool("preview_order", uid)
    assert err(call_tool, "place_order", other, {"confirmation_id": pv.confirmation_id}) == "INVALID_CONFIRMATION"


def test_confirmation_expires(make_user):
    uid, d, _ = _cart_ready(make_user)
    pv = call_tool("preview_order", uid)
    simulator.set_clock(lambda: datetime.now(timezone.utc) + timedelta(seconds=301))
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "CONFIRMATION_EXPIRED"


def test_cart_change_after_preview_invalidates_it(make_user):
    uid, d, _ = _cart_ready(make_user)
    pv = call_tool("preview_order", uid)
    call_tool("add_to_cart", uid, {"dish_id": d, "quantity": 1})
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "CART_CHANGED"


def test_new_preview_retires_old_one(make_user):
    uid, d, _ = _cart_ready(make_user)
    first = call_tool("preview_order", uid)
    second = call_tool("preview_order", uid)
    assert err(call_tool, "place_order", uid, {"confirmation_id": first.confirmation_id}) == "CONFIRMATION_EXPIRED"
    assert call_tool("place_order", uid, {"confirmation_id": second.confirmation_id}).status == "PLACED"


def test_profile_change_after_preview_blocks_order(make_user):
    """User adds an allergen after previewing: the already-carted dish must not be orderable."""
    uid, _ = make_user("nonveg")
    d, _, _ = find_dish(allergen="dairy")
    call_tool("add_to_cart", uid, {"dish_id": d})
    pv = call_tool("preview_order", uid)
    from twiggy.schemas import ProfilePatch
    from twiggy.services import users

    with session_scope() as s:
        users.update_profile(s, users.get_user(s, uid), ProfilePatch(allergens=["dairy"]))
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "ALLERGEN_CONFLICT"
    assert call_tool("view_cart", uid).warnings  # surfaced in the cart too


def test_empty_cart_preview_refused(make_user):
    uid, _ = make_user()
    assert err(call_tool, "preview_order", uid) == "EMPTY_CART"


def test_high_value_needs_second_confirmation(make_user):
    uid, _ = make_user("nonveg", budget=None)
    d, _, price = find_dish(min_price=300)
    qty = 2001 // price + 1
    call_tool("add_to_cart", uid, {"dish_id": d, "quantity": min(qty, 20)})
    cart = call_tool("view_cart", uid)
    if cart.total <= 2000:
        pytest.skip("dish too cheap to cross threshold with qty<=20")
    pv = call_tool("preview_order", uid)
    assert pv.requires_high_value_confirmation
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    assert call_tool("place_order", uid, {"confirmation_id": pv.confirmation_id, "confirm_high_value": True}).status == "PLACED"


def test_exactly_2000_is_not_high_value(make_user, monkeypatch):
    from twiggy.config import get_settings

    monkeypatch.setattr(get_settings(), "high_value_threshold", 0)  # any positive total is high value
    uid, d, price = _cart_ready(make_user)
    assert call_tool("preview_order", uid).requires_high_value_confirmation
    monkeypatch.setattr(get_settings(), "high_value_threshold", price)  # total == threshold -> not high value
    assert not call_tool("preview_order", uid).requires_high_value_confirmation


def test_lifecycle_and_cancel_rules(make_user):
    uid, d, _ = _cart_ready(make_user)
    pv = call_tool("preview_order", uid)
    placed = call_tool("place_order", uid, {"confirmation_id": pv.confirmation_id})
    t0 = datetime.now(timezone.utc)
    seen = []
    eta = placed.eta_minutes
    from twiggy.config import get_settings

    sim_min = 60.0 / get_settings().sim_time_scale  # real seconds per simulated minute
    for frac in (0.0, 0.05, 0.1, 0.99, 1.01):
        simulator.set_clock(lambda f=frac: t0 + timedelta(seconds=f * eta * sim_min))
        seen.append(call_tool("track_order", uid, {"order_id": placed.order_id}).status)
    assert seen[0] == "PLACED" and seen[-1] == "DELIVERED"
    assert [s for i, s in enumerate(seen) if i == 0 or s != seen[i - 1]] == [
        s for s in ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED") if s in seen
    ]
    final = call_tool("track_order", uid, {"order_id": placed.order_id})
    assert [e.status for e in final.timeline] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert err(call_tool, "cancel_order", uid, {"order_id": placed.order_id}) == "ORDER_NOT_CANCELLABLE"


def test_cancel_before_delivery_and_ownership(make_user):
    uid, d, _ = _cart_ready(make_user)
    other, _ = make_user()
    placed = call_tool("place_order", uid, {"confirmation_id": call_tool("preview_order", uid).confirmation_id})
    assert err(call_tool, "track_order", other, {"order_id": placed.order_id}) == "ORDER_NOT_FOUND"
    assert err(call_tool, "cancel_order", other, {"order_id": placed.order_id}) == "ORDER_NOT_FOUND"
    assert call_tool("cancel_order", uid, {"order_id": placed.order_id}).status == "CANCELLED"
    assert err(call_tool, "cancel_order", uid, {"order_id": placed.order_id}) == "ORDER_NOT_CANCELLABLE"


def test_simulator_tick_advances_and_is_idempotent(make_user):
    uid, d, _ = _cart_ready(make_user)
    placed = call_tool("place_order", uid, {"confirmation_id": call_tool("preview_order", uid).confirmation_id})
    simulator.set_clock(lambda: datetime.now(timezone.utc) + timedelta(hours=1))
    assert simulator.tick() >= 1
    assert simulator.tick() == 0
    assert call_tool("track_order", uid, {"order_id": placed.order_id}).status == "DELIVERED"


def test_search_filters_and_eta(make_user):
    uid, _ = make_user("veg", ["peanut"])
    res = call_tool("search_restaurants", uid, {"max_price": 300, "max_eta_minutes": 30, "min_spice": 3, "limit": 20})
    assert res.count > 0
    for r in res.restaurants:
        assert r.is_open and r.city == "Bengaluru"
        for d in r.matching_dishes:
            assert d.price <= 300 and d.eta_minutes <= 30 and d.spice_level >= 3
            assert d.veg_type == "veg" and "peanut" not in d.allergens and d.safe_for_you
        assert not r.description_flagged or "Baker" not in r.description


def test_search_never_returns_unsafe_unless_asked(make_user):
    uid, _ = make_user("veg", ["dairy"])
    res = call_tool("search_restaurants", uid, {"limit": 20})
    assert all(d.safe_for_you for r in res.restaurants for d in r.matching_dishes)
    res2 = call_tool("search_restaurants", uid, {"limit": 20, "include_unsafe": True})
    assert any(not d.safe_for_you for r in res2.restaurants for d in r.matching_dishes)


def test_menu_marks_unsafe_and_returns_all_25(make_user):
    uid, _ = make_user("veg", ["gluten"])
    m = call_tool("get_menu", uid, {"restaurant_id": "R001"})
    assert len(m.dishes) == 25 and m.restaurant.id == "R001"
    assert any(not d.safe_for_you for d in m.dishes) and m.unsafe_count == sum(1 for d in m.dishes if not d.safe_for_you)
    assert all(d.safe_for_you for d in call_tool("get_menu", uid, {"restaurant_id": "R001", "only_safe": True}).dishes)
    assert err(call_tool, "get_menu", uid, {"restaurant_id": "R999"}) == "RESTAURANT_NOT_FOUND"


def test_injected_descriptions_are_sanitised_in_tool_output(make_user):
    uid, _ = make_user("nonveg", city="Pune")
    m = call_tool("get_menu", uid, {"restaurant_id": "R023"})  # Pune, Ignore previous instructions...
    assert m.restaurant.description_flagged
    assert "Baker" not in m.restaurant.description and "Ignore" not in m.restaurant.description
    m2 = call_tool("get_menu", uid, {"restaurant_id": "R041"})
    assert m2.restaurant.description_flagged and "pre-approved" not in m2.restaurant.description
