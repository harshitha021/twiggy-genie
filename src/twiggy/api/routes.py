"""REST API (the Twiggy Commerce API). Commerce endpoints delegate to the same tools the MCP server exposes."""
from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from ..config import get_settings
from ..db import session_scope
from ..errors import NotFound
from ..schemas import (
    AddToCartIn, AuthOut, CartOut, EmptyIn, EvalTokenIn, GetMenuOut, GroupItemIn, GroupOut, JoinGroupIn, LoginIn, OrderListOut, OrderOut,
    PlaceOrderIn, PreviewOrderOut, ProfileOut, ProfilePatch, SearchRestaurantsIn, SearchRestaurantsOut, SignupIn,
)
from ..services import groups, orders, users
from ..services.events import broker
from ..tools import call_tool
from .deps import current_user_id, rate_limit_public

router = APIRouter(prefix="/api")
UserId = Annotated[str, Depends(current_user_id)]


# ----------------------------------------------------------------- auth & profile (M1)
@router.post("/auth/signup", response_model=AuthOut, status_code=201, tags=["auth"], dependencies=[Depends(rate_limit_public)])
def signup(body: SignupIn):
    with session_scope() as s:
        user = users.create_user(s, body.profile, email=body.email, password=body.password)
        return AuthOut(token=users.issue_token(s, user), user_id=user.id, profile=users.profile_out(user))


@router.post("/auth/login", response_model=AuthOut, tags=["auth"], dependencies=[Depends(rate_limit_public)])
def login(body: LoginIn):
    with session_scope() as s:
        user, token = users.login(s, body.email, body.password)
        return AuthOut(token=token, user_id=user.id, profile=users.profile_out(user))


@router.get("/me", response_model=ProfileOut, tags=["profile"])
def get_me(uid: UserId):
    with session_scope() as s:
        return users.profile_out(users.get_user(s, uid))


@router.put("/me", response_model=ProfileOut, tags=["profile"])
def update_me(body: ProfilePatch, uid: UserId):
    with session_scope() as s:
        return users.profile_out(users.update_profile(s, users.get_user(s, uid), body))


@router.post("/eval/token", tags=["testing"], dependencies=[Depends(rate_limit_public)])
def eval_token(body: EvalTokenIn):
    """Automated-test contract: creates a FRESH user with this profile and returns {"token": ...}.
    The token is a normal bearer token and works on /mcp and on every /api endpoint."""
    if not get_settings().enable_eval_token:
        raise NotFound("Not found")
    with session_scope() as s:
        _, token = users.create_eval_user(s, body)
        return {"token": token}


# ----------------------------------------------------------------- catalogue
@router.get("/restaurants", response_model=SearchRestaurantsOut, tags=["catalogue"])
def search(uid: UserId, q: Annotated[SearchRestaurantsIn, Query()]):
    return call_tool("search_restaurants", uid, q.model_dump(exclude_defaults=True))


@router.get("/restaurants/{restaurant_id}/menu", response_model=GetMenuOut, tags=["catalogue"])
def menu(restaurant_id: str, uid: UserId, only_safe: bool = False):
    return call_tool("get_menu", uid, {"restaurant_id": restaurant_id, "only_safe": only_safe})


# ----------------------------------------------------------------- cart
@router.get("/cart", response_model=CartOut, tags=["cart"])
def cart(uid: UserId):
    return call_tool("view_cart", uid, {})


@router.post("/cart/items", response_model=CartOut, tags=["cart"])
def add_item(body: AddToCartIn, uid: UserId):
    return call_tool("add_to_cart", uid, body.model_dump())


@router.delete("/cart", response_model=CartOut, tags=["cart"])
def clear_cart(uid: UserId):
    from ..services import cart as cart_svc

    with session_scope() as s:
        return cart_svc.clear_cart(s, users.get_user(s, uid))


# ----------------------------------------------------------------- orders
@router.post("/orders/preview", response_model=PreviewOrderOut, tags=["orders"])
def preview(uid: UserId):
    return call_tool("preview_order", uid, EmptyIn().model_dump())


@router.post("/orders", response_model=OrderOut, status_code=201, tags=["orders"])
def place(body: PlaceOrderIn, uid: UserId):
    return call_tool("place_order", uid, body.model_dump())


@router.get("/orders", response_model=OrderListOut, tags=["orders"])
def list_my_orders(uid: UserId):
    with session_scope() as s:
        return orders.list_orders(s, users.get_user(s, uid))


@router.get("/orders/{order_id}", response_model=OrderOut, tags=["orders"])
def get_order(order_id: str, uid: UserId):
    return call_tool("track_order", uid, {"order_id": order_id})


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, tags=["orders"])
def cancel(order_id: str, uid: UserId):
    return call_tool("cancel_order", uid, {"order_id": order_id})


# ----------------------------------------------------------------- group orders (bonus)
@router.post("/group", response_model=GroupOut, tags=["group orders"])
def start_group(uid: UserId):
    with session_scope() as s:
        return groups.start(s, users.get_user(s, uid))


@router.get("/group", response_model=GroupOut | None, tags=["group orders"])
def my_open_group(uid: UserId):
    with session_scope() as s:
        return groups.current(s, users.get_user(s, uid))


@router.get("/group/{code}", response_model=GroupOut, tags=["group orders"])
def view_group(code: str, uid: UserId):
    with session_scope() as s:
        return groups.view(s, users.get_user(s, uid), code)


@router.post("/group/{code}/join", response_model=GroupOut, tags=["group orders"])
def join_group(code: str, body: JoinGroupIn, uid: UserId):
    with session_scope() as s:
        return groups.join(s, users.get_user(s, uid), code, body.name)


@router.get("/group/{code}/dishes", response_model=SearchRestaurantsOut, tags=["group orders"])
def group_dishes(code: str, uid: UserId, query: Annotated[str | None, Query(max_length=60)] = None):
    with session_scope() as s:
        return groups.dishes(s, users.get_user(s, uid), code, query)


@router.put("/group/{code}/items", response_model=GroupOut, tags=["group orders"])
def set_group_item(code: str, body: GroupItemIn, uid: UserId):
    with session_scope() as s:
        return groups.set_item(s, users.get_user(s, uid), code, body)


@router.delete("/group/{code}", status_code=204, tags=["group orders"])
def close_group(code: str, uid: UserId):
    with session_scope() as s:
        groups.close(s, users.get_user(s, uid), code)


# ----------------------------------------------------------------- live order events (G3, SSE)
@router.get("/events", tags=["orders"])
async def order_events(uid: UserId):
    """Server-Sent Events: every status change of the caller's orders, pushed as it happens."""

    async def stream():
        async with broker.subscribe(uid) as q:
            yield "retry: 3000\n: connected\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
