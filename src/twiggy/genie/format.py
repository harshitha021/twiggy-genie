"""Deterministic rendering of tool results for the user. The preview block is produced by code, so the
user ALWAYS sees the real cart that a confirmation id is bound to, whatever the model wrote."""
from __future__ import annotations


def rupees(n: int | float) -> str:
    return f"₹{int(n)}"


def _item_lines(c: dict) -> list[str]:
    """Cart lines; with several restaurants, each one gets its own heading, subtotal and ETA."""
    line = lambda i: f"- {i['quantity']} × {i['name']}{' (for ' + i['added_by'] + ')' if i['added_by'] else ''}: {rupees(i['line_total'])}"  # noqa: E731
    if len(c["restaurants"]) < 2:
        return [line(i) for i in c["items"]]
    out = []
    for g in c["restaurants"]:
        out.append(f"**{g['restaurant_name']}** ({rupees(g['total'])}, about {g['eta_minutes']} min)")
        out += [line(i) for i in c["items"] if i["restaurant_id"] == g["restaurant_id"]]
    return out


def render_preview(p: dict) -> str:
    lines = [f"**Cart preview: {p['restaurant_name']}**"]
    lines += _item_lines(p)
    fee = f" + delivery {rupees(p['delivery_fee'])}" if p["delivery_fee"] else ""
    lines.append(f"**Total: {rupees(p['total'])}**{fee} · ETA about {p['eta_minutes']} min")
    if len(p["restaurants"]) > 1:
        lines.append(f"This is {len(p['restaurants'])} separate deliveries, each with its own tracking.")
    lines.append(f"Deliver to: {p['delivery_address']}")
    if p["over_budget"]:
        lines.append(f"⚠️ This is {rupees(p['total'] - p['budget'])} above your budget of {rupees(p['budget'])}.")
    if p["requires_high_value_confirmation"]:
        lines.append("⚠️ This is a high-value order, so I will ask you to confirm twice.")
    lines.append("\nReply **yes** to place this order, or tell me what to change.")
    return "\n".join(lines)


def render_cart(c: dict) -> str:
    if not c["items"]:
        return "Your cart is empty."
    lines = [f"Your cart ({c['restaurant_name']}):"]
    lines += _item_lines(c)
    lines.append(f"Total: {rupees(c['total'])} · ETA about {c['eta_minutes']} min")
    lines += [f"⚠️ {w}" for w in c.get("warnings", [])]
    return "\n".join(lines)


def render_order(o: dict) -> str:
    steps = " → ".join(e["status"] for e in o["timeline"])
    extra = f" · about {o['eta_remaining_minutes']} min left" if o["status"] not in ("DELIVERED", "CANCELLED") else ""
    return (
        f"Order **{o['order_id']}** from {o['restaurant_name']} ({rupees(o['total'])}) is **{o['status']}**{extra}.\n"
        f"{o['message']}\nProgress: {steps}"
        + "".join(
            f"\nOrder **{r['order_id']}** from {r['restaurant_name']} ({rupees(r['total'])}) is **{r['status']}**"
            + (f" · about {r['eta_remaining_minutes']} min left" if r["status"] not in ("DELIVERED", "CANCELLED") else "") + "."
            for r in o["related_orders"]
        )
    )


def dish_line(d: dict, r: dict | None = None) -> str:
    where = f" at {r['name']}" if r else ""
    return f"{d['name']}{where} ({rupees(d['price'])}, spice {d['spice_level']}/5, ~{d['eta_minutes']} min)"
