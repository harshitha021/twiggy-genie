"""Group orders: friends add food by link, each checked against their own profile; only the host orders."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.test_commerce import err
from tests.test_multi_restaurant import order_count
from twiggy.db import session_scope
from twiggy.genie.agent import GenieAgent
from twiggy.genie.rules import RuleBrain
from twiggy.main import create_app
from twiggy.models import Dish, Restaurant
from twiggy.schemas import GroupItemIn, ProfilePatch
from twiggy.services import groups, memory, users
from twiggy.tools import call_tool


def do(fn, uid, *a):
    with session_scope() as s:
        return fn(s, users.get_user(s, uid), *a)


def dish(veg_type="veg", contains=None, without=(), city="Bengaluru", is_open=True, max_price=10_000):
    with session_scope() as s:
        for d in s.scalars(select(Dish).join(Restaurant).where(
                Restaurant.city == city, Restaurant.is_open == is_open, Dish.veg_type == veg_type, Dish.price <= max_price).order_by(Dish.id)):
            if (contains is None or contains in d.allergens) and not set(without) & set(d.allergens):
                return d.id
    raise AssertionError("no such dish")


def name(uid, value):
    do(lambda s, u: users.update_profile(s, u, ProfilePatch(name=value)), uid)


def put(uid, code, dish_id, quantity=1, member_id=None):
    return do(groups.set_item, uid, code, GroupItemIn(dish_id=dish_id, quantity=quantity, member_id=member_id))


@pytest.fixture
def party(make_user):
    """A veg host allergic to peanut in Bengaluru, and Ravi: non-veg, allergic to dairy, living in Mumbai."""
    host, _ = make_user("veg", ["peanut"], budget=5000)
    ravi, _ = make_user("nonveg", ["dairy"], city="Mumbai")
    name(host, "Harshitha")
    code = do(groups.start, host).code
    do(groups.join, ravi, code, "ravi kumar")
    return host, ravi, code


def test_each_dish_is_checked_for_the_person_who_eats_it(party):
    host, ravi, code = party
    chicken, dairy = dish("nonveg", without=["dairy"]), dish(contains="dairy")
    assert put(ravi, code, chicken).people[1].items[0].dish_id == chicken  # not veg, but the veg host does not eat it
    assert err(put, ravi, code, dairy) == "ALLERGEN_CONFLICT"
    assert err(call_tool, "add_to_cart", host, {"dish_id": chicken}) == "DIET_CONFLICT"  # the host's own rules are unchanged
    assert err(put, ravi, code, dish("nonveg", without=["dairy"], city="Mumbai")) == "CITY_MISMATCH"  # delivery goes to the host
    assert err(put, ravi, code, dish(without=["dairy"], is_open=False)) == "RESTAURANT_CLOSED"


def test_one_confirmation_orders_everything_and_marks_whose_it_is(party):
    host, ravi, code = party
    mine, his = dish(without=["peanut"]), dish("nonveg", without=["dairy"])
    call_tool("add_to_cart", host, {"dish_id": mine})
    put(ravi, code, his, 2)
    pv = call_tool("preview_order", host)
    assert {i.dish_id: i.added_by for i in pv.items} == {mine: "", his: "Ravi"}
    assert pv.total == call_tool("view_cart", host).total == sum(i.line_total for i in pv.items)
    call_tool("place_order", host, {"confirmation_id": pv.confirmation_id, "confirm_high_value": True})
    with session_scope() as s:
        listed = [i for o in __import__("twiggy.services.orders", fromlist=["x"]).list_orders(s, users.get_user(s, host)).orders for i in o.items]
    assert {i.dish_id: i.added_by for i in listed} == {mine: "", his: "Ravi"}
    assert order_count(ravi) == 0 and call_tool("view_cart", host).items == []
    seen = do(groups.view, ravi, code)
    assert seen.status == "ordered" and seen.orders and [p.items[0].dish_id for p in seen.people] == [mine, his]
    assert err(put, ravi, code, his) == "GROUP_CLOSED"


def test_same_dish_for_two_people_stays_two_lines(party):
    host, ravi, code = party
    both = dish(without=["peanut", "dairy"])
    call_tool("add_to_cart", host, {"dish_id": both})
    put(ravi, code, both, 3)
    assert [(i.added_by, i.quantity) for i in call_tool("view_cart", host).items] == [("", 1), ("Ravi", 3)]


def test_a_change_by_a_friend_cancels_the_confirmation(party):
    host, ravi, code = party
    call_tool("add_to_cart", host, {"dish_id": dish(without=["peanut"])})
    pv = call_tool("preview_order", host)
    put(ravi, code, dish("nonveg", without=["dairy"]))
    assert err(call_tool, "place_order", host, {"confirmation_id": pv.confirmation_id}) == "CART_CHANGED"
    assert order_count(host) == 0


def test_friends_allergy_added_later_blocks_checkout_without_naming_it(party):
    host, ravi, code = party
    d = dish(contains="gluten", without=["dairy"])
    put(ravi, code, d)
    do(lambda s, u: users.update_profile(s, u, ProfilePatch(allergens=["dairy", "gluten"])), ravi)
    with pytest.raises(Exception) as e:
        call_tool("preview_order", host)
    assert e.value.code == "ALLERGEN_CONFLICT" and "Ravi" in e.value.message and "gluten" not in e.value.message
    warnings = call_tool("view_cart", host).warnings
    assert any("Ravi" in w for w in warnings) and not any("gluten" in w for w in warnings)
    member = do(groups.current, host).people[1].member_id
    put(host, code, d, 0, member)  # the host can take it out
    assert call_tool("view_cart", host).items == []


def test_who_may_do_what(party, make_user):
    host, ravi, code = party
    d = dish("nonveg", without=["dairy"])
    put(ravi, code, d)
    stranger, _ = make_user()
    member = do(groups.current, host).people[1].member_id
    assert err(put, host, code, d, 5, member) == "NOT_YOUR_DISH"
    assert err(put, stranger, code, d) == "NOT_IN_GROUP"
    assert err(put, stranger, code, d, 0, member) == "NOT_IN_GROUP"
    assert err(do, groups.dishes, stranger, code, None) == "NOT_IN_GROUP"
    assert err(do, groups.close, ravi, code) == "GROUP_NOT_FOUND"
    assert err(do, groups.view, ravi, "wrong-code") == "GROUP_NOT_FOUND"
    peek = do(groups.view, stranger, code)
    assert not peek.joined and peek.people == [] and peek.total == 0
    assert err(do, groups.join, stranger, code, "") == "NAME_REQUIRED"
    assert err(call_tool, "preview_order", ravi) == "EMPTY_CART"  # a friend cannot order the host's cart


def test_friends_never_see_the_hosts_private_details(party):
    host, ravi, code = party
    do(lambda s, u: users.update_profile(s, u, ProfilePatch(address_text="12 Secret Street")), host)
    seen = do(groups.view, ravi, code).model_dump_json()
    assert "Harshitha" in seen and "Secret" not in seen and host not in seen and "peanut" not in seen


def test_friend_search_uses_own_diet_and_hosts_city(party):
    _, ravi, code = party
    out = do(groups.dishes, ravi, code, "chicken")
    found = [d for r in out.restaurants for d in r.matching_dishes]
    assert out.city == "Bengaluru" and found and all("dairy" not in d.allergens for d in found)


def test_stopping_removes_friends_food_and_a_new_link_is_new(party):
    host, ravi, code = party
    put(ravi, code, dish("nonveg", without=["dairy"]))
    assert do(groups.start, host).code == code  # same link while it is open
    do(groups.close, host, code)
    assert call_tool("view_cart", host).items == [] and err(put, ravi, code, dish("nonveg", without=["dairy"])) == "GROUP_CLOSED"
    assert do(groups.start, host).code != code


def test_friends_food_is_never_my_usual(party):
    host, ravi, code = party
    put(ravi, code, dish(without=["dairy", "peanut"]))
    pv = call_tool("preview_order", host)
    call_tool("place_order", host, {"confirmation_id": pv.confirmation_id, "confirm_high_value": True})
    assert do(memory.usual_order, host) is None


def test_genie_edits_only_the_hosts_dishes_and_still_orders_all(party):
    host, ravi, code = party
    call_tool("add_to_cart", host, {"dish_id": dish(without=["peanut"], max_price=300)})
    put(ravi, code, dish("nonveg", without=["dairy"], max_price=300))
    agent = GenieAgent(brain=RuleBrain(), fallback=None)
    r = agent.run_turn_sync(host, None, "make it two")
    assert {i.added_by: i.quantity for i in call_tool("view_cart", host).items} == {"": 2, "Ravi": 1}
    assert "(for Ravi)" in r["text"]
    agent.run_turn_sync(host, r["session_id"], "yes")
    assert order_count(host) >= 1 and do(groups.view, ravi, code).status == "ordered"


def test_rest_endpoints(make_user):
    with TestClient(create_app(run_simulator=False)) as c:
        (_, a), (_, b) = make_user(), make_user("nonveg")
        ha, hb = {"Authorization": "Bearer " + a}, {"Authorization": "Bearer " + b}
        assert c.get("/api/group", headers=ha).json() is None and c.post("/api/group").status_code == 401
        code = c.post("/api/group", headers=ha).json()["code"]
        assert c.post(f"/api/group/{code}/join", json={"name": "Meena"}, headers=hb).json()["people"][1]["name"] == "Meena"
        assert c.get(f"/api/group/{code}/dishes?query=chicken", headers=hb).json()["restaurants"]
        assert c.put(f"/api/group/{code}/items", json={"dish_id": dish("nonveg"), "quantity": 1}, headers=hb).json()["total"] > 0
        assert c.delete(f"/api/group/{code}", headers=ha).status_code == 204
