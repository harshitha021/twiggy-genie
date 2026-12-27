"""REST contract + a REAL MCP client talking Streamable HTTP to a live server."""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from twiggy.main import create_app


@pytest.fixture(scope="module")
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(create_app(run_simulator=True), host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    assert srv.started
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(timeout=5)


def eval_token(base, **profile):
    r = httpx.post(f"{base}/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_eval_token_contract_all_diets(server):
    tokens = {eval_token(server, diet=d) for d in ("veg", "jain", "eggetarian", "nonveg")}
    assert len(tokens) == 4  # fresh user each time
    me = httpx.get(f"{server}/api/me", headers={"Authorization": f"Bearer {eval_token(server, diet='jain', allergens=['peanut'], city='Pune', budget=321)}"}).json()
    assert me["diet"] == "jain" and me["allergens"] == ["peanut"] and me["city"] == "Pune" and me["budget"] == 321


def test_eval_token_validation(server):
    assert httpx.post(f"{server}/api/eval/token", json={"diet": "carnivore"}).status_code == 422
    assert httpx.post(f"{server}/api/eval/token", json={"city": "Atlantis"}).status_code == 422
    assert httpx.post(f"{server}/api/eval/token", json={"allergens": ["kryptonite"]}).status_code == 422


def test_signup_login_profile(server):
    body = {"email": "Asha@example.com", "password": "correct horse", "profile": {"diet": "veg", "allergens": ["Peanuts"], "city": "Delhi", "budget": 400, "address_text": "12 MG Road"}}
    r = httpx.post(f"{server}/api/auth/signup", json=body)
    assert r.status_code == 201 and r.json()["profile"]["allergens"] == ["peanut"]
    assert httpx.post(f"{server}/api/auth/signup", json=body).status_code == 409
    assert httpx.post(f"{server}/api/auth/login", json={"email": "asha@example.com", "password": "wrong"}).status_code == 401
    tok = httpx.post(f"{server}/api/auth/login", json={"email": "asha@example.com", "password": "correct horse"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    upd = httpx.put(f"{server}/api/me", headers=h, json={"diet": "jain", "budget": 250}).json()
    assert upd["diet"] == "jain" and upd["budget"] == 250 and upd["address_text"] == "12 MG Road"


def test_rest_requires_auth_and_scopes_users(server):
    assert httpx.get(f"{server}/api/cart").status_code == 401
    assert httpx.get(f"{server}/api/cart", headers={"Authorization": "Bearer nope"}).status_code == 401
    t1, t2 = eval_token(server, diet="nonveg"), eval_token(server, diet="nonveg")
    h1, h2 = {"Authorization": f"Bearer {t1}"}, {"Authorization": f"Bearer {t2}"}
    dish = httpx.get(f"{server}/api/restaurants", headers=h1, params={"limit": 1}).json()["restaurants"][0]["matching_dishes"][0]["id"]
    assert httpx.post(f"{server}/api/cart/items", headers=h1, json={"dish_id": dish}).json()["item_count"] == 1
    assert httpx.get(f"{server}/api/cart", headers=h2).json()["item_count"] == 0


def test_rest_full_order_flow_and_sse(server):
    token = eval_token(server, diet="nonveg")
    h = {"Authorization": f"Bearer {token}"}
    dish = httpx.get(f"{server}/api/restaurants", headers=h, params={"limit": 1}).json()["restaurants"][0]["matching_dishes"][0]["id"]
    httpx.post(f"{server}/api/cart/items", headers=h, json={"dish_id": dish})
    cid = httpx.post(f"{server}/api/orders/preview", headers=h).json()["confirmation_id"]
    assert httpx.post(f"{server}/api/orders", headers=h, json={"confirmation_id": "cnf_bogus_bogus"}).status_code == 422
    order = httpx.post(f"{server}/api/orders", headers=h, json={"confirmation_id": cid})
    assert order.status_code == 201
    oid = order.json()["order_id"]
    # live push: the background simulator should emit later statuses without any polling
    seen = set()
    with httpx.stream("GET", f"{server}/api/events", headers=h, timeout=40) as r:
        for line in r.iter_lines():
            if line.startswith("data:"):
                ev = json.loads(line[5:])
                if ev["order_id"] == oid:
                    seen.add(ev["status"])
                if "DELIVERED" in seen:
                    break
    assert {"ACCEPTED", "DELIVERED"} <= seen


def test_health(server):
    assert httpx.get(f"{server}/healthz").json() == {"status": "ok"}
    assert httpx.get(f"{server}/readyz").json()["restaurants"] == 120


def test_mcp_requires_bearer(server):
    assert httpx.post(f"{server}/mcp", json={}).status_code == 401
    r = httpx.post(f"{server}/mcp", json={}, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401 and "www-authenticate" in r.headers


async def test_mcp_real_client_full_flow(server):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    token = eval_token(server, diet="veg", allergens=["peanut"], budget=500)
    async with streamablehttp_client(f"{server}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}
            for t in tools.values():  # typed input AND output schemas (M3)
                assert t.inputSchema["type"] == "object" and t.outputSchema, t.name
            assert tools["place_order"].inputSchema["required"] == ["confirmation_id"]

            menu = await session.call_tool("get_menu", {"restaurant_id": "R001"})
            assert not menu.isError and len(menu.structuredContent["dishes"]) == 25
            safe = next(d for d in menu.structuredContent["dishes"] if d["safe_for_you"])
            unsafe = next(d for d in menu.structuredContent["dishes"] if not d["safe_for_you"])

            bad = await session.call_tool("add_to_cart", {"dish_id": unsafe["id"]})
            assert bad.isError and any(c in bad.content[0].text for c in ("ALLERGEN_CONFLICT", "DIET_CONFLICT"))

            added = await session.call_tool("add_to_cart", {"dish_id": safe["id"], "quantity": 2})
            assert added.structuredContent["item_count"] == 2
            noconf = await session.call_tool("place_order", {"confirmation_id": "cnf_forged_forged_forged"})
            assert noconf.isError and "INVALID_CONFIRMATION" in noconf.content[0].text
            pv = await session.call_tool("preview_order", {})
            cid = pv.structuredContent["confirmation_id"]
            placed = await session.call_tool("place_order", {"confirmation_id": cid})
            assert placed.structuredContent["status"] == "PLACED"
            again = await session.call_tool("place_order", {"confirmation_id": cid})
            assert again.isError and "CONFIRMATION_ALREADY_USED" in again.content[0].text
            tracked = await session.call_tool("track_order", {})
            assert tracked.structuredContent["order_id"] == placed.structuredContent["order_id"]
            cancelled = await session.call_tool("cancel_order", {"order_id": placed.structuredContent["order_id"]})
            assert cancelled.structuredContent["status"] == "CANCELLED"


async def test_mcp_users_are_isolated(server):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def cart_count(token):
        async with streamablehttp_client(f"{server}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return (await s.call_tool("view_cart", {})).structuredContent["item_count"]

    a, b = eval_token(server, diet="nonveg"), eval_token(server, diet="nonveg")
    async with streamablehttp_client(f"{server}/mcp", headers={"Authorization": f"Bearer {a}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("search_restaurants", {"limit": 1})
            dish = res.structuredContent["restaurants"][0]["matching_dishes"][0]["id"]
            await s.call_tool("add_to_cart", {"dish_id": dish})
    assert await cart_count(a) == 1
    assert await cart_count(b) == 0
