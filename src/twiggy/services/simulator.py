"""Order lifecycle simulator: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.

Status is a pure function of elapsed time, so it is correct even with no background worker: every read
calls `advance()` which lazily persists any steps that are due. A background ticker additionally
advances orders so that status changes are *pushed* to clients (G3)."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import insert_if_missing, session_scope
from ..models import Order, OrderEvent
from .events import broker

log = logging.getLogger(__name__)

LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
ACTIVE = LIFECYCLE[:-1]
CANCELLABLE = ("PLACED", "ACCEPTED", "PREPARING")
TERMINAL = ("DELIVERED", "CANCELLED")

_clock = lambda: datetime.now(timezone.utc)  # noqa: E731  (tests monkeypatch via set_clock)


def set_clock(fn) -> None:
    global _clock
    _clock = fn


def now() -> datetime:
    return _clock()


def schedule(order: Order) -> dict[str, timedelta]:
    """Offsets from placed_at at which each status begins. ETA = prep + travel (the brief)."""
    eta = order.prep_minutes + order.travel_minutes
    k = 60.0 / get_settings().sim_time_scale  # real seconds per simulated minute
    mins = {
        "PLACED": 0.0,
        "ACCEPTED": 0.04 * eta,
        "PREPARING": 0.08 * eta,
        "OUT_FOR_DELIVERY": float(order.prep_minutes),
        "DELIVERED": float(eta),
    }
    return {s: timedelta(seconds=m * k) for s, m in mins.items()}


def eta_remaining_minutes(order: Order, at: datetime | None = None) -> int:
    if order.status in TERMINAL:
        return 0
    at = at or now()
    k = 60.0 / get_settings().sim_time_scale
    elapsed_sim_min = (at - order.placed_at).total_seconds() / k
    return max(0, round(order.prep_minutes + order.travel_minutes - elapsed_sim_min))


def seconds_until(order: Order, status: str) -> int:
    """Real seconds until this order reaches `status` (0 if it already has, or was cancelled)."""
    if order.status in TERMINAL:
        return 0
    return max(0, math.ceil((order.placed_at + schedule(order)[status] - now()).total_seconds()))


def advance(session: Session, order: Order, at: datetime | None = None) -> list[dict]:
    """Persist every lifecycle step that is due. Returns the new events (for publishing after commit)."""
    if order.status in TERMINAL:
        return []
    at = at or now()
    due = [s for s, off in schedule(order).items() if order.placed_at + off <= at]
    if set(due) <= {e.status for e in order.events}:
        return []
    # The worker and several readers can get here together. Lock the order, look again, and let the database
    # keep one row per step, so each change is saved and announced once.
    session.refresh(order, ["status"], with_for_update=True)
    if order.status in TERMINAL:
        session.refresh(order, ["events"])
        return []
    new: list[dict] = []
    for status in due:
        ts = order.placed_at + schedule(order)[status]
        if insert_if_missing(session, OrderEvent, order_id=order.id, status=status, at=ts):
            new.append({"type": "order_status", "order_id": order.id, "status": status, "at": ts.isoformat()})
    order.status = due[-1]
    session.flush()
    session.refresh(order, ["events"])
    return new


def publish_events(user_id: str, events: list[dict]) -> None:
    for e in events:
        broker.publish(user_id, e)


def tick() -> int:
    """One simulator pass over all non-terminal orders. Returns number of status changes."""
    changes = 0
    pending: list[tuple[str, list[dict]]] = []
    with session_scope() as session:
        for order in session.scalars(select(Order).where(Order.status.in_(ACTIVE)).order_by(Order.id)):
            ev = advance(session, order)
            if ev:
                changes += len(ev)
                pending.append((order.user_id, ev))
    for uid, ev in pending:  # publish only after the transaction committed
        publish_events(uid, ev)
    return changes


async def run_forever() -> None:
    interval = get_settings().sim_tick_seconds
    while True:
        try:
            await asyncio.to_thread(tick)
        except asyncio.CancelledError:
            raise
        except Exception:  # keep the worker alive
            log.exception("simulator tick failed")
        await asyncio.sleep(interval)

