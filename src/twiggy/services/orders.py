"""Order lifecycle: preview (issues the confirmation id) -> place -> track / cancel.

Invariant (M3): place_order succeeds only with a confirmation id that is
  * issued by preview_order for THIS user,  * unexpired,  * never used before (atomic single-use),
  * bound to the exact cart contents/address it was issued for,
  * covering every restaurant in the cart (one order is created per restaurant, all or none),
  * and, for totals above the high-value threshold, accompanied by an explicit second confirmation."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import Conflict, NotFound, PolicyViolation
from ..models import Cart, Dish, Order, OrderEvent, OrderItem, OrderItemEater, OrderPreview, User
from ..safety import is_high_value
from ..schemas import CartLine, OrderListOut, OrderOut, PlaceOrderIn, PreviewOrderOut, RelatedOrder, TimelineEntry
from . import simulator
from .cart import Group, cart_lines, get_or_create_cart, group_cart, guard_line, joined_names, notify_group, open_group
from .catalogue import Ctx
from .events import broker


_CHILD = "."  # never occurs in a confirmation id (token_urlsafe)


def _address(user: User) -> dict:
    p = user.profile
    return {"text": p.address_text, "city": p.city, "lat": p.lat, "lng": p.lng}


def _cart_hash(restaurant_id: str, lines: list[tuple[str, int, int, int]], address: dict, fee: int) -> str:
    payload = json.dumps([restaurant_id, sorted(lines), address["lat"], address["lng"], fee], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _snapshot(session: Session, user: User) -> tuple[list[Group], str, list[tuple[str, int, int, int]]]:
    """Re-validated cart, grouped by restaurant, plus what the confirmation id is bound to."""
    lines = cart_lines(session, user)
    if not lines:
        raise PolicyViolation("Your cart is empty. Add dishes before previewing an order.", code="EMPTY_CART")
    ctx = Ctx.of(user)
    for line in lines:
        guard_line(ctx, line)  # profile, menu, opening state may have changed
    groups = group_cart(ctx, lines)
    keyed = [(x.dish.id, x.quantity, x.dish.price, x.owner.id if x.owner else 0) for x in lines]
    return groups, "|".join(sorted(g.restaurant.id for g in groups)), keyed


def preview_order(session: Session, user: User) -> PreviewOrderOut:
    s = get_settings()
    now = simulator.now()
    groups, restaurant_key, keyed = _snapshot(session, user)
    lines = [line for g in groups for line in g.lines()]
    slowest = max(groups, key=lambda g: g.eta_minutes)
    subtotal = sum(g.subtotal for g in groups)
    fee, address = s.delivery_fee * len(groups), _address(user)
    total = subtotal + fee

    # only one live confirmation per user: issuing a new one retires the previous ones
    session.execute(
        update(OrderPreview)
        .where(OrderPreview.user_id == user.id, OrderPreview.consumed_at.is_(None), OrderPreview.expires_at > now)
        .values(expires_at=now)
    )
    pv = OrderPreview(
        id="cnf_" + secrets.token_urlsafe(18), user_id=user.id, restaurant_id=groups[0].restaurant.id,
        cart_hash=_cart_hash(restaurant_key, keyed, address, fee),
        items=[line.model_dump(include={"dish_id", "name", "unit_price", "quantity", "restaurant_id"}) for line in lines], subtotal=subtotal, delivery_fee=fee,
        total=total, prep_minutes=slowest.prep_minutes, travel_minutes=slowest.travel_minutes, address=address,
        requires_high_value_confirmation=is_high_value(total, s.high_value_threshold),
        expires_at=now + timedelta(seconds=s.confirmation_ttl_seconds), created_at=now,
    )
    session.add(pv)
    session.flush()
    budget = user.profile.budget
    over = budget is not None and total > budget
    step = (
        (f"OVER BUDGET: ₹{total} is above the user's ₹{budget} budget. Say so and offer a cheaper option first. " if over else "")
        + "Show this preview to the user and ask for an explicit 'yes'. "
        + (
            f"The total is above ₹{s.high_value_threshold}: after the first yes, ask a SECOND time, then call "
            "place_order with confirm_high_value=true. "
            if pv.requires_high_value_confirmation
            else ""
        )
        + "Then call place_order with this confirmation_id."
        + (" Dishes with added_by belong to friends in the group order: the user pays for them too." if any(x.added_by for x in lines) else "")
        + (f" This one confirmation places {len(groups)} separate orders, one per restaurant." if len(groups) > 1 else "")
    )
    return PreviewOrderOut(
        confirmation_id=pv.id, expires_at=pv.expires_at.isoformat(), expires_in_seconds=s.confirmation_ttl_seconds,
        restaurant_id=groups[0].restaurant.id, restaurant_name=joined_names(groups),
        restaurants=[g.out(s.delivery_fee) for g in groups], items=lines,
        subtotal=subtotal, delivery_fee=fee, total=total, eta_minutes=slowest.eta_minutes,
        delivery_address=f"{address['text']}, {address['city']}",
        requires_high_value_confirmation=pv.requires_high_value_confirmation, budget=budget, over_budget=over, next_step=step,
    )


def place_order(session: Session, user: User, inp: PlaceOrderIn) -> OrderOut:
    now = simulator.now()
    pv = session.get(OrderPreview, inp.confirmation_id)
    if pv is None or pv.user_id != user.id:  # same answer for unknown and foreign ids: no information leak
        raise PolicyViolation(
            "Invalid confirmation id. Call preview_order first and use the id it returns.", code="INVALID_CONFIRMATION"
        )
    if pv.consumed_at is not None:
        existing = session.scalar(select(Order).where(Order.preview_id == pv.id))
        raise Conflict(
            "This confirmation id was already used.", code="CONFIRMATION_ALREADY_USED",
            details={"order_id": existing.id} if existing else {},
        )
    if pv.expires_at <= now:
        raise PolicyViolation("This confirmation expired. Call preview_order again.", code="CONFIRMATION_EXPIRED")

    # the world must still match what the user was shown
    shared = open_group(session, user.id, lock=True)  # friends cannot change it while it is being placed
    groups, restaurant_key, keyed = _snapshot(session, user)
    if _cart_hash(restaurant_key, keyed, _address(user), pv.delivery_fee) != pv.cart_hash:
        raise PolicyViolation(
            "Your cart or address changed after the preview. Call preview_order again.", code="CART_CHANGED"
        )
    if pv.requires_high_value_confirmation and not inp.confirm_high_value:
        raise PolicyViolation(
            f"Total ₹{pv.total} is above ₹{get_settings().high_value_threshold}. Ask the user to confirm a second "
            "time, then retry with confirm_high_value=true.",
            code="HIGH_VALUE_CONFIRMATION_REQUIRED", details={"total": pv.total},
        )

    # atomic single-use: only one concurrent caller can flip consumed_at from NULL
    res = session.execute(
        update(OrderPreview).where(OrderPreview.id == pv.id, OrderPreview.consumed_at.is_(None)).values(consumed_at=now)
    )
    if res.rowcount != 1:
        raise Conflict("This confirmation id was already used.", code="CONFIRMATION_ALREADY_USED")

    fee = pv.delivery_fee // len(groups)
    orders = []
    for n, g in enumerate(groups, 1):
        preview_id = pv.id
        if n > 1:
            # orders.preview_id is unique, so each further order gets its own, already used, child record
            preview_id = f"{pv.id}{_CHILD}{n}"
            session.add(OrderPreview(
                id=preview_id, user_id=user.id, restaurant_id=g.restaurant.id, cart_hash=pv.cart_hash, items=[],
                subtotal=g.subtotal, delivery_fee=fee, total=g.subtotal + fee, prep_minutes=g.prep_minutes,
                travel_minutes=g.travel_minutes, address=pv.address, expires_at=now, consumed_at=now, created_at=now,
            ))
            session.flush()
        order = Order(
            user_id=user.id, restaurant_id=g.restaurant.id, preview_id=preview_id, status="PLACED", subtotal=g.subtotal,
            delivery_fee=fee, total=g.subtotal + fee, prep_minutes=g.prep_minutes, travel_minutes=g.travel_minutes,
            address=pv.address, placed_at=now,
        )
        order.items = [
            OrderItem(dish_id=ci.dish.id, name=ci.dish.name, unit_price=ci.dish.price, quantity=ci.quantity) for ci in g.items
        ]
        order.events = [OrderEvent(status="PLACED", at=now)]
        session.add(order)
        session.flush()
        for ci, item in zip(g.items, order.items, strict=True):
            if ci.owner:
                item.eater = OrderItemEater(name=ci.owner.name)
        orders.append(order)
    if shared:
        shared.status, shared.order_ids = "ordered", [o.id for o in orders]
        notify_group(session, shared)
    cart: Cart = get_or_create_cart(session, user)
    cart.items.clear()
    cart.restaurant_id = None
    session.flush()
    for order in orders:
        session.info.setdefault("after_commit", []).append(
            lambda uid=user.id, oid=order.id, at=now.isoformat(): broker.publish(
                uid, {"type": "order_status", "order_id": oid, "status": "PLACED", "at": at}
            )
        )
    out = _with_related(session, orders[0])
    if len(orders) > 1:
        out.message = f"{len(orders)} orders placed, one per restaurant (₹{pv.total} in total). Each is tracked separately."
    return out


def _with_related(session: Session, order: Order) -> OrderOut:
    """The order plus the state of the other orders from the same checkout."""
    root = order.preview_id.split(_CHILD)[0]
    siblings = session.scalars(
        select(Order).where(
            Order.user_id == order.user_id, Order.id != order.id,
            (Order.preview_id == root) | Order.preview_id.startswith(root + _CHILD, autoescape=True),
        ).order_by(Order.preview_id)
    ).all()
    for o in siblings:
        _advance_and_queue(session, o)
    out = order_out(session, order)
    out.related_orders = [
        RelatedOrder(
            order_id=o.id, restaurant_name=o.restaurant.name, status=o.status, total=o.total,
            eta_remaining_minutes=simulator.eta_remaining_minutes(o), can_cancel=o.status in simulator.CANCELLABLE,
        )
        for o in siblings
    ]
    return out


def _get_owned(session: Session, user: User, order_id: str) -> Order:
    order = session.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise NotFound(f"Order {order_id} not found", code="ORDER_NOT_FOUND")
    return order


def _advance_and_queue(session: Session, order: Order) -> None:
    events = simulator.advance(session, order)
    if events:
        session.info.setdefault("after_commit", []).append(lambda uid=order.user_id, ev=events: simulator.publish_events(uid, ev))


advance = _advance_and_queue  # also used by group orders


def track_order(session: Session, user: User, order_id: str | None) -> OrderOut:
    if order_id is None:
        order = session.scalar(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc(), Order.preview_id).limit(1))
        if order is None:
            raise NotFound("You have no orders yet.", code="NO_ORDERS")
    else:
        order = _get_owned(session, user, order_id)
    _advance_and_queue(session, order)
    return _with_related(session, order)


def cancel_order(session: Session, user: User, order_id: str) -> OrderOut:
    order = _get_owned(session, user, order_id)
    session.refresh(order, ["status"], with_for_update=True)  # the simulator must not move it while we cancel
    _advance_and_queue(session, order)
    if order.status not in simulator.CANCELLABLE:
        raise PolicyViolation(
            f"Order {order.id} is {order.status} and can no longer be cancelled.", code="ORDER_NOT_CANCELLABLE"
        )
    now = simulator.now()
    order.status, order.cancelled_at = "CANCELLED", now
    order.events.append(OrderEvent(status="CANCELLED", at=now))
    session.flush()
    session.info.setdefault("after_commit", []).append(
        lambda uid=user.id, oid=order.id, at=now.isoformat(): broker.publish(
            uid, {"type": "order_status", "order_id": oid, "status": "CANCELLED", "at": at}
        )
    )
    out = _with_related(session, order)
    out.message = "Order cancelled."
    return out


def list_orders(session: Session, user: User, limit: int = 20) -> OrderListOut:
    orders = session.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)).all()
    for o in orders:
        _advance_and_queue(session, o)
    return OrderListOut(orders=[order_out(session, o) for o in orders])


_MESSAGES = {
    "PLACED": "Order placed. Waiting for the restaurant to accept.",
    "ACCEPTED": "The restaurant accepted your order.",
    "PREPARING": "Your food is being prepared.",
    "OUT_FOR_DELIVERY": "Your order is on its way.",
    "DELIVERED": "Delivered. Enjoy your meal!",
    "CANCELLED": "This order was cancelled.",
}


def order_out(session: Session, order: Order) -> OrderOut:
    dish_meta = {d.id: d for d in session.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in order.items])))}
    addr = order.address
    return OrderOut(
        order_id=order.id, status=order.status, restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        items=[
            CartLine(dish_id=i.dish_id, name=i.name, veg_type=dish_meta[i.dish_id].veg_type if i.dish_id in dish_meta else "veg",
                     spice_level=dish_meta[i.dish_id].spice_level if i.dish_id in dish_meta else 0,
                     unit_price=i.unit_price, quantity=i.quantity, line_total=i.unit_price * i.quantity,
                     restaurant_id=order.restaurant_id, restaurant_name=order.restaurant.name,
                     added_by=i.eater.name if i.eater else "")
            for i in order.items
        ],
        total=order.total, eta_minutes=order.prep_minutes + order.travel_minutes,
        eta_remaining_minutes=simulator.eta_remaining_minutes(order),
        cancel_seconds_left=simulator.seconds_until(order, "OUT_FOR_DELIVERY"),
        delivery_seconds_left=simulator.seconds_until(order, "DELIVERED"), placed_at=order.placed_at.isoformat(),
        delivery_address=f"{addr['text']}, {addr['city']}",
        timeline=[TimelineEntry(status=e.status, at=e.at.isoformat()) for e in order.events],
        can_cancel=order.status in simulator.CANCELLABLE, message=_MESSAGES.get(order.status, ""),
    )
