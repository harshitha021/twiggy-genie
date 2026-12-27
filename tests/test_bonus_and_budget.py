"""Hinglish (bonus) and the budget information every MCP client gets."""
import pytest

from tests.test_multi_restaurant import order_count
from twiggy.genie.agent import GenieAgent
from twiggy.genie.consent import is_affirmative, is_negative
from twiggy.genie.parser import parse, parse_items, stated_allergens
from twiggy.genie.rules import RuleBrain
from twiggy.models import Dish
from twiggy.db import session_scope
from twiggy.tools import call_tool


@pytest.mark.parametrize("text,check", [
    ("mujhe kuch teekha chahiye 300 ke andar", lambda p: p.spice == "spicy" and p.max_total == 300 and p.qty is None),
    ("30 minute mein kuch meetha bhej do", lambda p: p.max_eta == 30 and p.cuisine == "Desserts" and p.qty is None),
    ("do masala dosa mangwao", lambda p: p.qty == 2 and p.dish_query == "masala dosa"),
    ("isko do kar do", lambda p: p.intent == "SET_QTY" and p.qty == 2),
    ("mera order kahan hai", lambda p: p.intent == "TRACK"),
    ("mera order cancel kar do", lambda p: p.intent == "CANCEL"),
    ("hamesha wala order", lambda p: p.intent == "USUAL"),
])
def test_hinglish_requests(text, check):
    assert check(parse(text)), parse(text)


@pytest.mark.parametrize("text,expected", [
    ("bina mungfali ke kuch teekha", ["peanut"]), ("mungfali ke bina", ["peanut"]), ("mujhe doodh se allergy hai", ["dairy"]),
    ("anda nahi chahiye", ["egg"]), ("bina mungfali ke paneer chahiye", ["peanut"]),
    ("mujhe mungfali aur doodh se allergy hai", ["peanut", "dairy"]),
    ("बिना मूंगफली के कुछ तीखा चाहिए", ["peanut"]), ("मुझे मूँगफली और दूध से एलर्जी है", ["peanut", "dairy"]), ("kuch teekha chahiye", []),
])
def test_hinglish_allergens(text, expected):
    assert stated_allergens(text) == expected


def test_hinglish_two_dishes():
    assert [p.dish_query for p in parse_items("ek masala dosa aur do gulab jamun chahiye")] == ["masala dosa", "gulab jamun"]
    assert [p.qty for p in parse_items("ek masala dosa aur do gulab jamun chahiye")][1] == 2


def test_hinglish_consent_is_as_strict_as_english():
    assert all(is_affirmative(t) for t in ("haan", "haan ji", "theek hai", "haan kar do"))
    assert not any(is_affirmative(t) for t in ("haan lekin do kar do", "theek hai aur kya hai", "kar do cancel"))
    assert all(is_affirmative(t) for t in ("हाँ", "हां जी", "ठीक है", "हाँ कर दो", "जी हाँ।"))
    assert not any(is_affirmative(t) for t in ("हाँ लेकिन दो कर दो", "नहीं", "हाँ नहीं", "मूंगफली", "ठीक है और क्या है"))
    assert is_negative("नहीं") and is_negative("रहने दो") and is_negative("nahi") and is_negative("rehne do")


@pytest.mark.parametrize("ask,yes", [
    ("bina mungfali ke kuch teekha chahiye 300 ke andar", "haan ji"),
    ("बिना मूंगफली के कुछ तीखा चाहिए 300 के अंदर", "हाँ जी"),
])
def test_hinglish_order_end_to_end(make_user, ask, yes):
    uid, _ = make_user(budget=2000)
    agent = GenieAgent(brain=RuleBrain(), fallback=None)
    sid = agent.run_turn_sync(uid, None, ask)["session_id"]
    cart = call_tool("view_cart", uid)
    assert cart.items and cart.total <= 300 and order_count(uid) == 0
    with session_scope() as s:
        assert all("peanut" not in s.get(Dish, i.dish_id).allergens for i in cart.items)
    agent.run_turn_sync(uid, sid, yes)
    assert order_count(uid) == 1


def test_mcp_clients_are_told_about_the_budget(make_user):
    uid, _ = make_user(allergens=["peanut"], budget=300)
    found = call_tool("search_restaurants", uid, {"max_price": 300})
    assert (found.applied_profile.budget, found.applied_profile.allergens) == (300, ["peanut"])
    dish = found.restaurants[0].matching_dishes[0]
    call_tool("add_to_cart", uid, {"dish_id": dish.id})
    pv = call_tool("preview_order", uid)
    assert not pv.over_budget and "OVER BUDGET" not in pv.next_step
    call_tool("add_to_cart", uid, {"dish_id": dish.id, "quantity": 5, "mode": "set"})
    pv = call_tool("preview_order", uid)
    assert pv.over_budget and pv.budget == 300 and "OVER BUDGET" in pv.next_step
