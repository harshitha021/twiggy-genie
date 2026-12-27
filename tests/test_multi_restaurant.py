"""One checkout, several restaurants: one confirmation, one order (and one tracking) per restaurant."""
import pytest
from sqlalchemy import select

from tests.test_commerce import err
from twiggy.db import session_scope
from twiggy.genie.agent import GenieAgent
from twiggy.genie.parser import parse_items
from twiggy.genie.rules import RuleBrain
from twiggy.models import Dish, Order, Restaurant
from twiggy.tools import call_tool


def two_dishes(city="Bengaluru"):
    """Safe veg dishes from two different open restaurants."""
    with session_scope() as s:
        found = {}
        for d in s.scalars(select(Dish).join(Restaurant).where(Restaurant.city == city, Restaurant.is_open == True, Dish.veg_type == "veg")):  # noqa: E712
            found.setdefault(d.restaurant_id, (d.id, d.restaurant_id, d.price))
        return list(found.values())[:2]


@pytest.fixture
def cart(make_user):
    uid, _ = make_user(budget=5000)
    (d1, r1, p1), (d2, r2, p2) = two_dishes()
    call_tool("add_to_cart", uid, {"dish_id": d1})
    call_tool("add_to_cart", uid, {"dish_id": d2, "quantity": 2})
    return uid, (d1, r1, p1), (d2, r2, p2)


@pytest.fixture
def agent():
    return GenieAgent(brain=RuleBrain(), fallback=None)


def order_count(uid):
    with session_scope() as s:
        return len(s.scalars(select(Order).where(Order.user_id == uid)).all())


def test_one_confirmation_places_one_order_per_restaurant(cart):
    uid, (d1, r1, p1), (d2, r2, p2) = cart
    pv = call_tool("preview_order", uid)
    assert [g.restaurant_id for g in pv.restaurants] == [r1, r2] and pv.total == p1 + 2 * p2
    first = call_tool("place_order", uid, {"confirmation_id": pv.confirmation_id})
    (rel,) = first.related_orders
    second = call_tool("track_order", uid, {"order_id": rel.order_id})
    assert (first.restaurant_id, first.total) == (r1, p1) and (second.restaurant_id, second.total) == (r2, 2 * p2)
    assert [i.dish_id for i in first.items] == [d1] and [i.dish_id for i in second.items] == [d2]
    assert second.related_orders[0].order_id == first.order_id
    assert call_tool("track_order", uid).order_id == first.order_id
    assert call_tool("view_cart", uid).item_count == 0


def test_confirmation_cannot_be_reused_or_derived(cart):
    uid, *_ = cart
    cid = call_tool("preview_order", uid).confirmation_id
    call_tool("place_order", uid, {"confirmation_id": cid})
    for used in (cid, cid + ".2"):  # .2 is the internal record of the second order
        assert err(call_tool, "place_order", uid, {"confirmation_id": used}) in ("CONFIRMATION_ALREADY_USED", "EMPTY_CART")
    assert order_count(uid) == 2


def test_changing_either_restaurant_invalidates_the_confirmation(cart):
    uid, _, (d2, _, _) = cart
    cid = call_tool("preview_order", uid).confirmation_id
    call_tool("add_to_cart", uid, {"dish_id": d2, "quantity": 1, "mode": "set"})
    assert err(call_tool, "place_order", uid, {"confirmation_id": cid}) == "CART_CHANGED"
    assert order_count(uid) == 0


def test_high_value_rule_uses_the_combined_total(make_user):
    uid, _ = make_user(budget=9000)
    for dish, _, price in two_dishes():
        call_tool("add_to_cart", uid, {"dish_id": dish, "quantity": 1200 // price + 1})
    pv = call_tool("preview_order", uid)
    assert pv.total > 2000 and all(g.total <= 2000 for g in pv.restaurants)
    assert err(call_tool, "place_order", uid, {"confirmation_id": pv.confirmation_id}) == "HIGH_VALUE_CONFIRMATION_REQUIRED"


def test_cancelling_one_leaves_the_other(cart):
    uid, *_ = cart
    first = call_tool("place_order", uid, {"confirmation_id": call_tool("preview_order", uid).confirmation_id})
    out = call_tool("cancel_order", uid, {"order_id": first.order_id})
    assert out.status == "CANCELLED" and out.related_orders[0].status != "CANCELLED"


def test_removing_the_first_restaurant_keeps_the_second(cart):
    uid, (d1, _, _), (_, r2, _) = cart
    after = call_tool("add_to_cart", uid, {"dish_id": d1, "quantity": 0, "mode": "set"})
    assert after.restaurant_id == r2 and len(after.restaurants) == 1


@pytest.mark.parametrize("text,queries", [
    ("order a masala dosa and two gulab jamun", ["masala dosa", "gulab jamun"]),
    ("masala dosa, no dairy and egg", []),
    ("chicken biryani for two", []),
    ("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian", []),
])
def test_parse_items(text, queries):
    assert [p.dish_query for p in parse_items(text)] == queries


def test_shared_price_cap_is_split():
    assert [p.max_total for p in parse_items("masala dosa and gulab jamun under 400")] == [200, 200]


def test_chat_orders_from_two_restaurants_with_one_yes(agent, make_user):
    uid, _ = make_user(budget=2000)
    r = agent.run_turn_sync(uid, None, "order a masala dosa and a paneer dish from different restaurants")
    cart = call_tool("view_cart", uid)
    assert len(cart.restaurants) == 2 and "2 separate deliveries" in r["text"] and order_count(uid) == 0
    placed = agent.run_turn_sync(uid, r["session_id"], "yes")["text"]
    assert order_count(uid) == 2 and all(g.restaurant_name in placed for g in cart.restaurants)
    ask = agent.run_turn_sync(uid, r["session_id"], "cancel my order")["text"]
    assert "Which one" in ask and call_tool("track_order", uid).status != "CANCELLED"
    agent.run_turn_sync(uid, r["session_id"], "cancel both orders")
    out = call_tool("track_order", uid)
    assert out.status == "CANCELLED" and out.related_orders[0].status == "CANCELLED"


def test_chat_also_add_keeps_the_first_restaurant(agent, make_user):
    uid, _ = make_user(budget=2000)
    sid = agent.run_turn_sync(uid, None, "order a masala dosa")["session_id"]
    agent.run_turn_sync(uid, sid, "also add a paneer dish from another restaurant")
    assert len(call_tool("view_cart", uid).restaurants) == 2


def test_allergen_is_blocked_in_every_restaurant(agent, make_user):
    uid, _ = make_user(allergens=["dairy"], budget=2000)
    agent.run_turn_sync(uid, None, "order a masala dosa and a paneer dish")
    with session_scope() as s:
        for line in call_tool("view_cart", uid).items:
            assert "dairy" not in s.get(Dish, line.dish_id).allergens


def test_yes_places_the_shown_order_even_if_the_model_would_preview_again(make_user):
    """Seen with a real model: it re-ran preview_order after 'yes', which expired the approved confirmation."""

    class PreviewsEveryTurn:
        name, streams = "fake", False

        def run(self, turn):
            for dish, _, _ in two_dishes():
                turn.tools.call("add_to_cart", {"dish_id": dish, "quantity": 1, "mode": "set"})
            turn.tools.call("preview_order", {})
            turn.tools.call("place_order", {})
            return "ok"

    uid, _ = make_user(budget=2000)
    genie = GenieAgent(brain=PreviewsEveryTurn(), fallback=None)
    sid = genie.run_turn_sync(uid, None, "two dishes please")["session_id"]
    assert order_count(uid) == 0
    genie.run_turn_sync(uid, sid, "yes")
    assert order_count(uid) == 2


def test_cancel_countdown_ends_exactly_when_cancelling_stops(cart):
    from datetime import datetime, timedelta, timezone

    from twiggy.services import simulator

    uid, *_ = cart
    start = datetime.now(timezone.utc)
    simulator.set_clock(lambda: start)
    first = call_tool("place_order", uid, {"confirmation_id": call_tool("preview_order", uid).confirmation_id})
    second = first.related_orders[0].order_id
    left = first.cancel_seconds_left
    assert 0 < left < first.delivery_seconds_left
    simulator.set_clock(lambda: start + timedelta(seconds=left))
    out = call_tool("track_order", uid, {"order_id": first.order_id})
    assert out.status == "OUT_FOR_DELIVERY" and out.cancel_seconds_left == 0 and not out.can_cancel
    assert err(call_tool, "cancel_order", uid, {"order_id": first.order_id}) == "ORDER_NOT_CANCELLABLE"
    simulator.set_clock(lambda: start)
    assert call_tool("cancel_order", uid, {"order_id": second}).cancel_seconds_left == 0
