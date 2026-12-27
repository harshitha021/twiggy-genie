"""Group orders (bonus): friends add their own food to one order through a shared link.

* Every dish is checked against the profile of the person who will eat it, when it is added and again at checkout.
* Friends' dishes live beside the host's cart, so only the host can preview, confirm, pay for and cancel the order.
* Friends never see the host's address, email or profile."""
from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import Conflict, NotFound, PolicyViolation, ValidationFailed
from ..models import Dish, GroupItem, GroupMember, GroupOrder, Order, Restaurant, User, utcnow
from ..schemas import GroupItemIn, GroupLine, GroupOrderStatus, GroupOut, GroupPerson, SearchRestaurantsIn, SearchRestaurantsOut
from . import catalogue
from .cart import GROUP_TTL, cart_lines, friend_ctx, guard_dish, notify_group, open_group
from .catalogue import Ctx
from .users import first_name

MAX_FRIENDS = 10
MAX_DISHES_EACH = 10


def _group(session: Session, code: str, *, lock: bool = False) -> GroupOrder:
    group = session.get(GroupOrder, code, with_for_update=lock)
    if group is None:
        raise NotFound("This group order link is not valid.", code="GROUP_NOT_FOUND")
    return group


def _is_open(group: GroupOrder) -> bool:
    return group.status == "open" and group.created_at > utcnow() - GROUP_TTL


def _require_open(group: GroupOrder) -> None:
    if not _is_open(group):
        raise Conflict("This group order is no longer open.", code="GROUP_CLOSED")


def _member(group: GroupOrder, user: User) -> GroupMember | None:
    return next((m for m in group.members if m.user_id == user.id), None)


def start(session: Session, user: User) -> GroupOut:
    """Open a group order on the user's cart. Asking again returns the one that is already open."""
    group = open_group(session, user.id)
    if group is None:
        group = GroupOrder(code=secrets.token_urlsafe(12), host_id=user.id, status="open", created_at=utcnow())
        session.add(group)
        session.flush()
    return view(session, user, group.code)


def current(session: Session, user: User) -> GroupOut | None:
    group = open_group(session, user.id)
    return view(session, user, group.code) if group else None


def join(session: Session, user: User, code: str, name: str = "") -> GroupOut:
    group = _group(session, code, lock=True)
    _require_open(group)
    if user.id != group.host_id and _member(group, user) is None:
        shown = first_name(name) or first_name(user.profile.name)
        if not shown:
            raise ValidationFailed("Enter your name so your friends know which food is yours.", code="NAME_REQUIRED")
        if len(group.members) >= MAX_FRIENDS:
            raise PolicyViolation(f"This group order already has {MAX_FRIENDS} friends.", code="GROUP_FULL")
        group.members.append(GroupMember(user_id=user.id, name=shown))
        session.flush()
        notify_group(session, group)
    return view(session, user, code)


def set_item(session: Session, user: User, code: str, inp: GroupItemIn) -> GroupOut:
    """A friend sets the quantity of a dish of their own (0 removes it). The host may only remove a friend's dish."""
    group = _group(session, code, lock=True)
    _require_open(group)
    if inp.member_id is not None and user.id == group.host_id:
        member = next((m for m in group.members if m.id == inp.member_id), None)
        if inp.quantity != 0:
            raise PolicyViolation("You can remove a friend's dish, but only they can add or change it.", code="NOT_YOUR_DISH")
    else:
        member = _member(group, user)
        if member and inp.member_id not in (None, member.id):
            member = None
    if member is None:
        raise NotFound("Join this group order first.", code="NOT_IN_GROUP")

    existing = next((i for i in member.items if i.dish_id == inp.dish_id), None)
    if inp.quantity == 0:
        if existing:
            member.items.remove(existing)
    else:
        dish = session.get(Dish, inp.dish_id)
        if dish is None:
            raise NotFound(f"Dish {inp.dish_id} not found", code="DISH_NOT_FOUND")
        guard_dish(friend_ctx(Ctx.of(group.host), member.user), dish, session.get(Restaurant, dish.restaurant_id))
        if existing:
            existing.quantity = inp.quantity
        elif len(member.items) >= MAX_DISHES_EACH:
            raise PolicyViolation(f"At most {MAX_DISHES_EACH} different dishes per person.", code="CART_FULL")
        else:
            member.items.append(GroupItem(dish_id=dish.id, quantity=inp.quantity, dish=dish))
    session.flush()
    notify_group(session, group)
    return view(session, user, code)


def close(session: Session, user: User, code: str) -> None:
    group = _group(session, code, lock=True)
    if group.host_id != user.id:
        raise NotFound("This group order link is not valid.", code="GROUP_NOT_FOUND")
    if group.status == "open":
        group.status = "closed"
        session.flush()
        notify_group(session, group)


def dishes(session: Session, user: User, code: str, query: str | None) -> SearchRestaurantsOut:
    """Dishes this friend may eat, from restaurants that deliver to the host."""
    group = _group(session, code)
    _require_open(group)
    if _member(group, user) is None:
        raise NotFound("Join this group order first.", code="NOT_IN_GROUP")
    out = catalogue.search_restaurants(
        session, user, SearchRestaurantsIn(query=query or None, limit=20), ctx=friend_ctx(Ctx.of(group.host), user)
    )
    used = {line.dish.restaurant_id for line in cart_lines(session, group.host)}
    out.restaurants.sort(key=lambda r: r.id not in used)  # fewer deliveries: restaurants already in the order come first
    return out


def _line(dish_id: str, name: str, price: int, quantity: int, restaurant: str) -> GroupLine:
    return GroupLine(dish_id=dish_id, name=name, quantity=quantity, unit_price=price, line_total=price * quantity, restaurant_name=restaurant)


def view(session: Session, user: User, code: str) -> GroupOut:
    from .orders import advance  # imported here: orders imports cart, which this module shares

    group = _group(session, code)
    is_host, me = group.host_id == user.id, _member(group, user)
    host_name = first_name(group.host.profile.name) or "Your friend"
    status = group.status if group.status != "open" or _is_open(group) else "closed"
    out = GroupOut(
        code=group.code, status=status, is_host=is_host, joined=is_host or me is not None, my_member_id=me.id if me else None,
        host_name=host_name, city=group.host.profile.city,
    )
    if not out.joined:
        return out  # a stranger with the link learns nothing more until they join

    host_lines: list[GroupLine] = []
    if status == "open":
        host_lines = [
            _line(x.dish.id, x.dish.name, x.dish.price, x.quantity, x.dish.restaurant.name)
            for x in cart_lines(session, group.host) if x.owner is None
        ]
    elif status == "ordered":
        for o in session.scalars(select(Order).where(Order.id.in_(group.order_ids or [])).order_by(Order.preview_id)):
            advance(session, o)
            out.orders.append(GroupOrderStatus(restaurant_name=o.restaurant.name, status=o.status))
            host_lines += [_line(i.dish_id, i.name, i.unit_price, i.quantity, o.restaurant.name) for i in o.items if i.eater is None]
    people = [GroupPerson(member_id=None, name=host_name, is_host=True, items=host_lines, total=sum(x.line_total for x in host_lines))]
    for m in group.members:
        lines = [_line(i.dish.id, i.dish.name, i.dish.price, i.quantity, i.dish.restaurant.name) for i in m.items]
        people.append(GroupPerson(member_id=m.id, name=m.name, items=lines, total=sum(x.line_total for x in lines)))
    out.people, out.total = people, sum(p.total for p in people)
    return out


__all__ = ["start", "current", "join", "set_item", "close", "dishes", "view"]
