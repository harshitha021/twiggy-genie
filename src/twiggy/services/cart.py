"""Per-user cart. The guardrails run HERE (server side), so no client or model can bypass them."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import NotFound, PolicyViolation
from ..models import Cart, CartItem, Dish, GroupMember, GroupOrder, Restaurant, User, utcnow
from ..safety import check_dish, is_high_value
from ..schemas import AddToCartIn, CartLine, CartOut, RestaurantGroup
from .catalogue import Ctx, travel_for
from .events import broker

GROUP_TTL = timedelta(hours=6)  # a shared link stops working after this


def get_or_create_cart(session: Session, user: User) -> Cart:
    cart = session.get(Cart, user.id, with_for_update=True)
    if cart is None:
        # Two first requests can arrive together: the database keeps one row and ignores the other insert.
        dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
        session.execute(dialect.insert(Cart).values(user_id=user.id).on_conflict_do_nothing())
        cart = session.get(Cart, user.id, with_for_update=True)
    assert cart is not None
    return cart


# ------------------------------------------------------------------ friends' dishes (group orders)
def open_group(session: Session, host_id: str, *, lock: bool = False) -> GroupOrder | None:
    q = select(GroupOrder).where(
        GroupOrder.host_id == host_id, GroupOrder.status == "open", GroupOrder.created_at > utcnow() - GROUP_TTL
    ).order_by(GroupOrder.created_at.desc()).limit(1)
    return session.scalar(q.with_for_update() if lock else q)


def friend_ctx(host: Ctx, friend: User) -> Ctx:
    """The friend's own diet and allergens, delivered to the host's address."""
    p = friend.profile
    return Ctx(p.diet, tuple(p.allergens or ()), host.lat, host.lng, host.city, None)


def notify_group(session: Session, group: GroupOrder) -> None:
    """Tell everyone in the group, after commit, that it changed."""
    for uid in [group.host_id, *(m.user_id for m in group.members)]:
        session.info.setdefault("after_commit", []).append(
            lambda uid=uid, code=group.code: broker.publish(uid, {"type": "group", "code": code})
        )


def _changed(session: Session, user: User) -> CartOut:
    group = open_group(session, user.id)
    if group:
        notify_group(session, group)
    return view_cart(session, user)


@dataclass
class Line:
    dish: Dish
    quantity: int
    owner: GroupMember | None = None  # None: the user's own dish


def cart_lines(session: Session, user: User) -> list[Line]:
    """Everything that would be ordered: the user's own dishes, then those of friends in an open group order."""
    cart, group = session.get(Cart, user.id), open_group(session, user.id)
    lines = [Line(i.dish, i.quantity) for i in cart.items] if cart else []
    return lines + [Line(i.dish, i.quantity, m) for m in (group.members if group else []) for i in m.items]


def guard_line(ctx: Ctx, line: Line) -> None:
    """guard_dish for whoever eats this dish. The host is not told which allergy or diet a friend has."""
    if line.owner is None:
        return guard_dish(ctx, line.dish, line.dish.restaurant)
    try:
        guard_dish(friend_ctx(ctx, line.owner.user), line.dish, line.dish.restaurant)
    except PolicyViolation as e:
        if e.code not in ("ALLERGEN_CONFLICT", "DIET_CONFLICT"):
            raise
        raise PolicyViolation(
            f"{line.dish.base_name} no longer fits {line.owner.name}'s food preferences. Remove it before ordering.", code=e.code
        ) from None


@dataclass
class Group:
    """The part of a cart that comes from one restaurant."""

    restaurant: Restaurant
    items: list[Line]
    subtotal: int
    prep_minutes: int
    travel_minutes: int

    @property
    def eta_minutes(self) -> int:
        return self.prep_minutes + self.travel_minutes

    def out(self, fee: int) -> RestaurantGroup:
        return RestaurantGroup(
            restaurant_id=self.restaurant.id, restaurant_name=self.restaurant.name, subtotal=self.subtotal,
            delivery_fee=fee, total=self.subtotal + fee, eta_minutes=self.eta_minutes,
        )

    def lines(self) -> list[CartLine]:
        return [
            CartLine(
                dish_id=ci.dish.id, name=ci.dish.name, veg_type=ci.dish.veg_type, spice_level=ci.dish.spice_level,
                unit_price=ci.dish.price, quantity=ci.quantity, line_total=ci.dish.price * ci.quantity,
                restaurant_id=self.restaurant.id, restaurant_name=self.restaurant.name,
                added_by=ci.owner.name if ci.owner else "", member_id=ci.owner.id if ci.owner else None,
            )
            for ci in self.items
        ]


def group_cart(ctx: Ctx, lines: list[Line]) -> list[Group]:
    """Cart lines per restaurant, in the order the restaurants were first added."""
    by_restaurant: dict[str, list[Line]] = {}
    for ci in lines:
        by_restaurant.setdefault(ci.dish.restaurant_id, []).append(ci)
    return [
        Group(
            restaurant=items[0].dish.restaurant, items=items, subtotal=sum(i.dish.price * i.quantity for i in items),
            prep_minutes=max(i.dish.prep_minutes for i in items), travel_minutes=travel_for(ctx, items[0].dish.restaurant)[1],
        )
        for items in by_restaurant.values()
    ]


def joined_names(groups: list[Group]) -> str:
    return " + ".join(g.restaurant.name for g in groups)


def guard_dish(ctx: Ctx, dish: Dish, restaurant: Restaurant) -> None:
    """Raise PolicyViolation unless this dish may be ordered by this user right now."""
    if not restaurant.is_open:
        raise PolicyViolation(
            f"{restaurant.name} is currently closed and cannot take orders.", code="RESTAURANT_CLOSED",
            details={"restaurant_id": restaurant.id},
        )
    if restaurant.city != ctx.city:
        raise PolicyViolation(
            f"{restaurant.name} is in {restaurant.city}, but your delivery city is {ctx.city}.", code="CITY_MISMATCH"
        )
    violations = check_dish(ctx.diet, list(ctx.allergens), dish)
    if violations:
        code = "ALLERGEN_CONFLICT" if any(v.code == "ALLERGEN" for v in violations) else "DIET_CONFLICT"
        raise PolicyViolation(
            f"Cannot add {dish.base_name}: it " + " and ".join(v.message for v in violations) + ".",
            code=code, details={"dish_id": dish.id},
        )


def view_cart(session: Session, user: User) -> CartOut:
    s = get_settings()
    ctx = Ctx.of(user)
    get_or_create_cart(session, user)
    everything = cart_lines(session, user)
    if not everything:
        return CartOut(
            restaurant_id=None, restaurant_name=None, items=[], item_count=0, subtotal=0, delivery_fee=0, total=0,
            eta_minutes=None, over_budget=False, budget=ctx.budget, requires_high_value_confirmation=False,
        )
    groups = group_cart(ctx, everything)
    warnings = []
    for ci in everything:  # a profile may have changed since adding
        if ci.owner is None:
            warnings += [f"{ci.dish.base_name} {v.message}. Remove it before ordering." for v in check_dish(ctx.diet, list(ctx.allergens), ci.dish)]
        elif check_dish(ci.owner.user.profile.diet, list(ci.owner.user.profile.allergens or ()), ci.dish):
            warnings.append(f"{ci.dish.base_name} no longer fits {ci.owner.name}'s food preferences. Remove it before ordering.")
    for g in groups:
        if not g.restaurant.is_open:
            warnings.append(f"{g.restaurant.name} is now closed.")
    lines = [line for g in groups for line in g.lines()]
    subtotal = sum(g.subtotal for g in groups)
    fee = s.delivery_fee * len(groups)  # each restaurant is a separate delivery
    total = subtotal + fee
    over = ctx.budget is not None and total > ctx.budget
    if over:
        warnings.append(f"Total ₹{total} is above your budget of ₹{ctx.budget}.")
    return CartOut(
        restaurant_id=groups[0].restaurant.id, restaurant_name=joined_names(groups),
        restaurants=[g.out(s.delivery_fee) for g in groups], items=lines,
        item_count=sum(line.quantity for line in lines), subtotal=subtotal, delivery_fee=fee, total=total,
        eta_minutes=max(g.eta_minutes for g in groups), over_budget=over, budget=ctx.budget,
        requires_high_value_confirmation=is_high_value(total, s.high_value_threshold), warnings=warnings,
    )


def add_to_cart(session: Session, user: User, inp: AddToCartIn) -> CartOut:
    s = get_settings()
    cart = get_or_create_cart(session, user)
    dish = session.get(Dish, inp.dish_id)
    if dish is None:
        raise NotFound(f"Dish {inp.dish_id} not found", code="DISH_NOT_FOUND")
    restaurant = session.get(Restaurant, dish.restaurant_id)
    assert restaurant is not None
    existing = next((i for i in cart.items if i.dish_id == dish.id), None)

    new_qty = inp.quantity if inp.mode == "set" else (existing.quantity if existing else 0) + inp.quantity
    if new_qty <= 0:  # removal
        if existing:
            cart.items.remove(existing)
            cart.restaurant_id = cart.items[0].dish.restaurant_id if cart.items else None
            session.flush()
        return _changed(session, user)
    if new_qty > s.max_qty_per_line:
        raise PolicyViolation(f"At most {s.max_qty_per_line} of one dish per order.", code="QUANTITY_LIMIT")

    guard_dish(Ctx.of(user), dish, restaurant)  # <- allergen / diet / open / city, always, before any mutation

    if inp.replace_cart and any(i.dish.restaurant_id != restaurant.id for i in cart.items):
        cart.items.clear()
        session.flush()
        existing = None
    if existing is None and len(cart.items) >= s.max_lines_per_cart:
        raise PolicyViolation("Cart has too many different dishes.", code="CART_FULL")

    if not cart.items:
        cart.restaurant_id = restaurant.id
    if existing:
        existing.quantity = new_qty
    else:
        cart.items.append(CartItem(cart_id=user.id, dish_id=dish.id, quantity=new_qty, dish=dish))
    session.flush()
    session.refresh(cart)
    return _changed(session, user)


def clear_cart(session: Session, user: User) -> CartOut:
    cart = get_or_create_cart(session, user)
    cart.items.clear()
    cart.restaurant_id = None
    session.flush()
    return _changed(session, user)


def cart_dish_ids(session: Session, user: User) -> list[str]:
    return list(session.scalars(select(CartItem.dish_id).where(CartItem.cart_id == user.id)))
