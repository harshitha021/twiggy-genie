"""Preference memory from past orders (G2): "your usual from Meghana's?"."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Dish, Order, Restaurant, User


def usual_order(session: Session, user: User) -> dict | None:
    """The user's most-ordered restaurant (ties: most recent) and what they last got there.

    Only items that are still safe/orderable are returned, so the 'usual' can never smuggle in an
    allergen added to the profile after the original order."""
    from ..safety import check_dish  # local import: avoid cycles

    orders = [
        o for o in session.scalars(
            select(Order).where(Order.user_id == user.id, Order.status != "CANCELLED").order_by(Order.placed_at.desc())
        )
        if any(i.eater is None for i in o.items)  # an order with only friends' food says nothing about this user
    ]
    if not orders:
        return None
    counts = Counter(o.restaurant_id for o in orders)
    top = max(counts.items(), key=lambda kv: (kv[1], -[o.restaurant_id for o in orders].index(kv[0])))[0]
    last = next(o for o in orders if o.restaurant_id == top)
    r = session.get(Restaurant, top)
    p = user.profile
    items = []
    for it in last.items:
        if it.eater is not None:  # a friend's dish from a group order
            continue
        d = session.get(Dish, it.dish_id)
        if d and not check_dish(p.diet, list(p.allergens or []), d):
            items.append({"dish_id": d.id, "name": d.name, "quantity": it.quantity, "unit_price": d.price})
    return {
        "restaurant_id": top, "restaurant_name": r.name if r else top, "times_ordered": counts[top],
        "is_open": bool(r and r.is_open), "items": items,
    }
