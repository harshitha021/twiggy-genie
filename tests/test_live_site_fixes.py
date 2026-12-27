"""Problems found on the deployed site."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from twiggy.db import session_scope
from twiggy.main import create_app
from twiggy.models import User
from twiggy.services import cart


def test_first_cart_opened_by_many_requests_at_once(make_user):
    """Only one request may create a new user's cart; the others must find it, not crash."""
    n = 8
    for _ in range(5):
        uid, _token = make_user()
        gate = Barrier(n)

        def open_cart(_, uid=uid, gate=gate):
            with session_scope() as s:
                user = s.get(User, uid)
                gate.wait(timeout=20)
                return cart.get_or_create_cart(s, user).user_id

        with ThreadPoolExecutor(n) as pool:
            assert list(pool.map(open_cart, range(n))) == [uid] * n


def test_browser_mcp_client_can_connect(make_user):
    """A browser asks permission first (OPTIONS, without the token). The real call still needs the token."""
    _uid, token = make_user()
    origin = {"Origin": "http://localhost:6274"}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    accept = {**origin, "Accept": "application/json, text/event-stream"}
    with TestClient(create_app(run_simulator=False)) as c:
        ask = c.options("/mcp", headers={
            **origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version",
        })
        assert ask.status_code == 200
        assert ask.headers["access-control-allow-origin"] == "*"
        assert "authorization" in ask.headers["access-control-allow-headers"].lower()

        refused = c.post("/mcp", headers=accept, json=call)
        assert refused.status_code == 401
        assert refused.headers["www-authenticate"].startswith("Bearer")
        assert c.options("/mcp").status_code == 401  # not a browser permission request

        ok = c.post("/mcp", headers={**accept, "Authorization": f"Bearer {token}"}, json=call)
        assert ok.status_code == 200 and len(ok.json()["result"]["tools"]) == 8
        assert ok.headers["access-control-allow-origin"] == "*"


def _place_order(make_user):
    from twiggy.schemas import AddToCartIn, PlaceOrderIn, SearchRestaurantsIn
    from twiggy.services import catalogue, orders

    uid, _token = make_user(budget=5000)
    with session_scope() as s:
        user = s.get(User, uid)
        found = catalogue.search_restaurants(s, user, SearchRestaurantsIn(limit=1))
        cart.add_to_cart(s, user, AddToCartIn(dish_id=found.restaurants[0].matching_dishes[0].id))
        preview = orders.preview_order(s, user)
        return uid, orders.place_order(s, user, PlaceOrderIn(confirmation_id=preview.confirmation_id)).order_id


def test_order_tracked_by_many_requests_at_once(make_user):
    """The worker and several readers may all notice the next step together: it is saved and announced once."""
    from datetime import timedelta

    from twiggy.models import Order
    from twiggy.services import simulator

    n, start = 8, simulator.now()
    simulator.set_clock(lambda: start)
    uid, oid = _place_order(make_user)
    simulator.set_clock(lambda: start + timedelta(hours=1))
    gate = Barrier(n)

    def track(_):
        with session_scope() as s:
            order = s.get(Order, oid)
            assert [e.status for e in order.events] == ["PLACED"]
            gate.wait(timeout=20)
            new = simulator.advance(s, order)
            return order.status, [e.status for e in order.events], [e["status"] for e in new]

    with ThreadPoolExecutor(n) as pool:
        seen = list(pool.map(track, range(n)))
    steps = list(simulator.LIFECYCLE)
    assert all(status == "DELIVERED" and events == steps for status, events, _ in seen)
    assert sorted(sum((new for *_, new in seen), [])) == sorted(steps[1:])
