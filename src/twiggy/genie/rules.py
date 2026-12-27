"""Deterministic rule-based brain. Same tools, same guardrails, no LLM: used when no API key is configured,
as an outage fallback and as the reproducible baseline for evals.

It never decides anything safety-relevant itself; it only chooses WHICH safe dish to try. The server-side
guardrails and the consent gate remain the enforcement point."""
from __future__ import annotations

from .format import dish_line, render_cart, render_order, rupees
from .gateway import ToolResult
from .parser import Parsed, parse, parse_items, tokens
from .turn import Turn

CLARIFY_GENERIC = (
    "What are you in the mood for? Tell me a cuisine (Biryani, Chinese, Desserts...), a dish, or a budget and "
    "I'll find something that fits your diet and allergies?"
)


def _name(turn: Turn) -> str:
    n = turn.profile.get("first_name")
    return f", {n}" if n else ""


class RuleBrain:
    name = "rules"

    def run(self, turn: Turn) -> str:
        if turn.consent_granted:
            return self._place(turn)
        p = parse(turn.text)
        handler = getattr(self, f"_h_{p.intent.lower()}", None)
        if handler is None:
            return CLARIFY_GENERIC
        return handler(turn, p)

    # ------------------------------------------------------------------ small helpers
    @staticmethod
    def _flatten(res: ToolResult) -> list[tuple[dict, dict]]:
        if not res.ok:
            return []
        return [(r, d) for r in res.data["restaurants"] for d in r["matching_dishes"]]

    @staticmethod
    def _key(p: Parsed):
        if p.spice in ("spicy", "very_spicy"):
            return lambda rd: (-rd[1]["spice_level"], -rd[1]["rating"], rd[1]["price"])
        if p.light or p.spice in ("mild", "less"):
            return lambda rd: (rd[1]["spice_level"], -rd[1]["rating"], rd[1]["price"])
        return lambda rd: (-rd[1]["rating"], rd[1]["eta_minutes"], rd[1]["price"])

    @staticmethod
    def _filters(p: Parsed, qty: int, *, relax: tuple[str, ...] = ()) -> dict:
        f: dict = {"limit": 10}
        if p.dish_query:
            f["query"] = p.dish_query
        elif p.cuisine:
            f["cuisine"] = p.cuisine
        if p.light and "light" not in relax and "cuisine" not in f:
            f["cuisine"] = "Healthy"
        if p.max_total and "price" not in relax:
            f["max_price"] = max(1, p.max_total // max(qty, 1))
        if p.max_eta and "eta" not in relax:
            f["max_eta_minutes"] = p.max_eta
        if p.spice in ("spicy",):
            f["min_spice"] = 3
        elif p.spice == "very_spicy":
            f["min_spice"] = 4
        elif p.spice in ("mild",) or p.light:
            f["max_spice"] = 2
        if p.veg_only:
            f["veg_only"] = True
        if p.exclude_allergens:
            f["exclude_allergens"] = p.exclude_allergens
        return f

    def _cart(self, turn: Turn) -> dict:
        """The user's own dishes. Friends' dishes in a group order are theirs to change, so edits never touch them."""
        cart = turn.tools.peek_cart()
        own = [i for i in cart["items"] if not i["added_by"]]
        used = {i["restaurant_id"] for i in own}
        return {**cart, "items": own, "restaurants": [r for r in cart["restaurants"] if r["restaurant_id"] in used]}

    @staticmethod
    def _find_line(cart: dict, term: str | None) -> dict | None:
        lines = cart["items"]
        if term:
            want = set(tokens(term))
            hits = [line for line in lines if want <= set(tokens(line["name"]))]
            if hits:
                return hits[0]
        return lines[0] if len(lines) == 1 else None

    def _preview(self, turn: Turn) -> ToolResult:
        return turn.tools.call("preview_order", {})

    def _finish_cart_change(self, turn: Turn, lead: str) -> str:
        """After any cart mutation: preview (the agent appends the rendered preview and asks for yes)."""
        prev = self._preview(turn)
        if not prev.ok:
            return f"{lead}\n\n{prev.error['message']}"
        warnings = [w for w in self._cart(turn).get("warnings", []) if "above your budget" not in w]  # the preview says it
        extra = ("\n" + "\n".join(f"⚠️ {w}" for w in warnings)) if warnings else ""
        return lead + extra

    # ------------------------------------------------------------------ intents
    def _h_greeting(self, turn: Turn, p: Parsed) -> str:
        hello = f"Hello{_name(turn)}! I'm Genie, your Twiggy assistant. I know your diet ({turn.profile['diet']}) and allergies, so I only suggest safe dishes."
        m = turn.memory
        if m and m["items"] and m["is_open"]:
            names = ", ".join(f"{i['quantity']} × {i['name']}" for i in m["items"])
            return f"{hello}\nWelcome back! Want your usual from **{m['restaurant_name']}** ({names})? Just say \"my usual\"."
        return hello + " What are you in the mood for?"

    def _h_thanks(self, turn: Turn, p: Parsed) -> str:
        return f"You're welcome{_name(turn)}! Anything else I can get you?"

    def _h_bare_reply(self, turn: Turn, p: Parsed) -> str:
        return "There is nothing waiting for your confirmation right now. What would you like to order?"

    def _h_unknown(self, turn: Turn, p: Parsed) -> str:
        return CLARIFY_GENERIC

    def _h_order(self, turn: Turn, p: Parsed) -> str:
        if not p.actionable:
            return (
                "Happy to help! What are you in the mood for: a cuisine, a particular dish, or something spicy or light, "
                "and is there a budget?"
            )
        items = parse_items(turn.text)
        if items:
            return self._order_several(turn, items)
        picked = self._choose(turn, p, self._cart_restaurants(turn) if p.other_restaurant else set())
        if isinstance(picked, str):
            return picked
        r, d = picked
        return self._add_and_preview(turn, r, d, p.qty or 1, keep=p.keep_cart or p.other_restaurant)

    def _cart_restaurants(self, turn: Turn) -> set[str]:
        return {g["restaurant_id"] for g in self._cart(turn)["restaurants"]}

    def _choose(self, turn: Turn, p: Parsed, skip: set[str]) -> tuple[dict, dict] | str:
        """The best (restaurant, dish) for one request, or a message explaining why there is none."""
        qty = p.qty or 1
        if p.restaurant_name:
            return self._choose_from_restaurant(turn, p, qty)
        filters = self._filters(p, qty)
        if skip:
            filters["limit"] = 20
        cands = self._flatten(turn.tools.call("search_restaurants", filters))
        if not cands and p.light:  # 'light' preferred Healthy but is only a preference
            cands = self._flatten(turn.tools.call("search_restaurants", {k: v for k, v in filters.items() if k != "cuisine"}))
        if not cands:
            return self._explain_none(turn, p, qty)
        cands = [rd for rd in cands if rd[0]["id"] not in skip]
        if not cands:
            return f"I couldn't find {p.dish_query or p.cuisine or 'that'} at a different restaurant that is safe for you. Is the same restaurant okay?"
        return sorted(cands, key=self._key(p))[0]

    def _order_several(self, turn: Turn, items: list[Parsed]) -> str:
        """Several dishes in one message, possibly from several restaurants: one cart, one preview, one yes."""
        keep = items[0].keep_cart
        used = self._cart_restaurants(turn) if keep else set()
        added, problems = [], []
        for p in items:
            picked = self._choose(turn, p, used if p.other_restaurant else set())
            if isinstance(picked, str):
                problems.append(picked)
                continue
            r, d = picked
            if not added and not keep:
                self._empty_cart(turn)
            qty = p.qty or 1
            res = turn.tools.call("add_to_cart", {"dish_id": d["id"], "quantity": qty, "mode": "set"})
            if res.ok:
                added.append(f"- {qty} × {dish_line(d, r)}")
                used.add(r["id"])
            else:
                problems.append(f"I couldn't add {d['name']}: {res.error['message']}")
        if not added:
            return "\n\n".join(problems)
        return self._finish_cart_change(turn, "\n".join(["I picked:", *added, *problems]))

    def _empty_cart(self, turn: Turn) -> None:
        for line in self._cart(turn)["items"]:
            turn.tools.call("add_to_cart", {"dish_id": line["dish_id"], "quantity": 0, "mode": "set"})

    def _add_and_preview(self, turn: Turn, r: dict, d: dict, qty: int, keep: bool = False) -> str:
        replaced = not keep and bool(self._cart_restaurants(turn) - {r["id"]})
        res = turn.tools.call("add_to_cart", {"dish_id": d["id"], "quantity": qty, "mode": "set", "replace_cart": not keep})
        if not res.ok:
            return f"I couldn't add that: {res.error['message']}"
        lead = f"I picked **{qty} × {dish_line(d, r)}**."
        if replaced:
            lead += " (I started a fresh cart. To order from both restaurants, say \"also add ...\".)"
        return self._finish_cart_change(turn, lead)

    def _choose_from_restaurant(self, turn: Turn, p: Parsed, qty: int) -> tuple[dict, dict] | str:
        f = self._filters(p, qty)
        f.pop("cuisine", None)
        f["restaurant_name"] = p.restaurant_name
        f["include_closed"] = True
        res = turn.tools.call("search_restaurants", f)
        rests = res.data["restaurants"] if res.ok else []
        if not rests:
            base = " ".join(p.restaurant_name.split()[:2])
            near = turn.tools.call("search_restaurants", {"restaurant_name": base, "limit": 3, "include_closed": True}) if base else None
            names = [r["name"] for r in (near.data["restaurants"] if near and near.ok else [])]
            tail = f" Did you mean {', '.join(names)}?" if names else " Want me to suggest something else instead?"
            return f"I couldn't find “{p.restaurant_name}” among Twiggy restaurants in {turn.profile['city']} (or nothing there fits your diet and allergies).{tail}"
        r = rests[0]
        if not r["is_open"]:
            return f"{r['name']} is closed right now, so it can't take orders. Want me to find something similar that's open?"
        dishes = [(r, d) for d in r["matching_dishes"]]
        if not dishes:
            return f"Nothing at {r['name']} fits your constraints. Want me to look elsewhere?"
        return sorted(dishes, key=self._key(p))[0]

    def _explain_none(self, turn: Turn, p: Parsed, qty: int) -> str:
        """Nothing safe matched: say WHY (allergen / diet / closed / no such place / constraint) and offer alternatives."""
        probe_f = {k: v for k, v in self._filters(p, qty, relax=("price", "eta", "light")).items() if k in ("query", "cuisine")}
        probe = turn.tools.call("search_restaurants", {**probe_f, "include_unsafe": True, "limit": 10})
        notes = probe.data.get("notes", []) if probe.ok else []
        unsafe = [d for _, d in self._flatten(probe) if not d["safe_for_you"]]
        reason = None
        if unsafe:
            pick = next((d for d in unsafe if any("allerg" in n for n in d["safety_notes"])), unsafe[0])
            reason = pick["safety_notes"][0]
            sample_r = next(r for r, d in self._flatten(probe) if d["id"] == pick["id"])
        else:
            sample_r = None

        # alternatives: first the same cuisine, then anything that satisfies the hard constraints
        alt_f = self._filters(p, qty)
        alt_f.pop("query", None)
        if sample_r:
            alt_f["cuisine"] = sample_r["cuisine"]
        alts = self._flatten(turn.tools.call("search_restaurants", alt_f))
        if not alts and "cuisine" in alt_f:
            alt_f.pop("cuisine")
            alts = self._flatten(turn.tools.call("search_restaurants", alt_f))
        alts = sorted(alts, key=self._key(p))[:3]

        # was it only price / ETA / spice? (relaxed search finds safe dishes)
        relaxed = None
        if (p.max_total or p.max_eta) and not unsafe:
            rf = self._filters(p, qty, relax=("price", "eta"))
            rr = sorted(self._flatten(turn.tools.call("search_restaurants", rf)), key=lambda rd: (rd[1]["price"], rd[1]["eta_minutes"]))
            relaxed = rr[0] if rr else None

        want = p.dish_query or p.cuisine or "that"
        parts: list[str] = []
        if reason:
            parts.append(f"I can't order {want} for you: {reason}.")
        elif relaxed:
            r, d = relaxed
            limit = []
            if p.max_total:
                limit.append(f"under {rupees(p.max_total)}")
            if p.max_eta:
                limit.append(f"within {p.max_eta} min")
            parts.append(
                f"I couldn't find anything safe for you {' and '.join(limit)}. The closest is {dish_line(d, r)}."
            )
        elif (cuisine_note := next((n for n in notes if n.startswith("No restaurants with cuisine")), None)):
            parts.append(cuisine_note)
        else:
            parts.append(f"I couldn't find a safe {want} for you in {turn.profile['city']}.")
        if alts:
            parts.append("Safe alternatives:\n" + "\n".join(f"{i}. {dish_line(d, r)}" for i, (r, d) in enumerate(alts, 1)))
            parts.append("Want me to add one of these?")
        else:
            parts.append("Want me to look for something different?")
        return "\n".join(parts)

    # ------------------------------------------------------------------ cart edits
    def _need_cart(self, turn: Turn) -> tuple[dict | None, str | None]:
        cart = self._cart(turn)
        if not cart["items"]:
            return None, "Your cart is empty. What would you like me to add or change?"
        return cart, None

    def _h_set_qty(self, turn: Turn, p: Parsed) -> str:
        cart, msg = self._need_cart(turn)
        if msg:
            return msg.replace("add or change", "make two of")
        if p.qty is None:
            return "How many would you like?"
        line = self._find_line(cart, p.target_term)
        if not line:
            return "Which item should I change the quantity of?"
        res = turn.tools.call("add_to_cart", {"dish_id": line["dish_id"], "quantity": p.qty, "mode": "set"})
        if not res.ok:
            return f"I couldn't change that: {res.error['message']}"
        return self._finish_cart_change(turn, f"Done, **{p.qty} × {line['name']}**.")

    def _h_add_more(self, turn: Turn, p: Parsed) -> str:
        cart, msg = self._need_cart(turn)
        if msg:
            return msg
        line = self._find_line(cart, p.target_term)
        if not line:
            return "Which item would you like more of?"
        res = turn.tools.call("add_to_cart", {"dish_id": line["dish_id"], "quantity": p.qty or 1, "mode": "add"})
        if not res.ok:
            return f"I couldn't add more: {res.error['message']}"
        return self._finish_cart_change(turn, f"Added {p.qty or 1} more {line['name']}.")

    def _h_remove(self, turn: Turn, p: Parsed) -> str:
        cart, msg = self._need_cart(turn)
        if msg:
            return msg
        line = self._find_line(cart, p.target_term)
        if not line:
            return "Which item should I remove?"
        turn.tools.call("add_to_cart", {"dish_id": line["dish_id"], "quantity": 0, "mode": "set"})
        if not self._cart(turn)["items"]:
            return f"Removed {line['name']}. Your cart is now empty. What else would you like?"
        return self._finish_cart_change(turn, f"Removed {line['name']}.")

    def _h_clear_cart(self, turn: Turn, p: Parsed) -> str:
        self._empty_cart(turn)
        return "Your cart is empty. What would you like to order instead?"

    def _h_show_cart(self, turn: Turn, p: Parsed) -> str:
        cart = turn.tools.call("view_cart", {}).data
        if not cart["items"]:
            return "Your cart is empty. What would you like to order?"
        return render_cart(cart) + "\nSay \"checkout\" when you're ready."

    def _h_checkout(self, turn: Turn, p: Parsed) -> str:
        if not turn.tools.peek_cart()["items"]:  # friends' dishes count here
            return "Your cart is empty. What would you like to order?"
        return self._finish_cart_change(turn, "Here's your order summary.")

    def _h_swap(self, turn: Turn, p: Parsed) -> str:
        cart, msg = self._need_cart(turn)
        if msg:
            return "There's nothing in your cart to swap yet. What would you like to order?"
        line = self._find_line(cart, p.target_term)
        if not line:
            return "Which item in your cart should I swap?"
        menu = turn.tools.call("get_menu", {"restaurant_id": line["restaurant_id"], "only_safe": True})
        dishes = menu.data["dishes"] if menu.ok else []
        cur = line["spice_level"]
        want = set(tokens(p.swap_to)) if p.swap_to else None
        cands = [d for d in dishes if d["id"] != line["dish_id"] and d["name"] != line["name"]]
        if want:
            cands = [d for d in cands if want <= set(tokens(d["name"]))]
        if p.spice in ("less", "mild"):
            cands = [d for d in cands if d["spice_level"] < cur or (p.spice == "mild" and d["spice_level"] <= 2)]
        elif p.spice == "more":
            cands = [d for d in cands if d["spice_level"] > cur]
        if not cands:
            return f"I couldn't find a suitable swap for {line['name']} on this menu that is safe for you. Want to try a different change?"
        cands.sort(key=lambda d: (d["veg_type"] != line["veg_type"], -d["rating"], abs(d["spice_level"] - (cur - 1)), d["price"]))
        new = cands[0]
        res = turn.tools.call("add_to_cart", {"dish_id": new["id"], "quantity": line["quantity"], "mode": "set"})
        if not res.ok:
            return f"I couldn't swap it: {res.error['message']}"
        turn.tools.call("add_to_cart", {"dish_id": line["dish_id"], "quantity": 0, "mode": "set"})
        return self._finish_cart_change(
            turn, f"Swapped **{line['name']}** (spice {cur}/5) for **{new['name']}** (spice {new['spice_level']}/5, {rupees(new['price'])})."
        )

    # ------------------------------------------------------------------ memory (G2), tracking, placing
    def _h_usual(self, turn: Turn, p: Parsed) -> str:
        m = turn.memory
        if not m:
            return "I don't have any past orders for you yet. What would you like to try?"
        if not m["items"] or not m["is_open"]:
            why = "is closed right now" if not m["is_open"] else "has nothing from your last order that is still safe for you"
            return f"Your usual restaurant, {m['restaurant_name']}, {why}. Want me to find something similar?"
        res = None
        for i, it in enumerate(m["items"]):
            res = turn.tools.call("add_to_cart", {"dish_id": it["dish_id"], "quantity": it["quantity"], "mode": "set", "replace_cart": i == 0})
            if not res.ok:
                return f"I couldn't rebuild your usual: {res.error['message']}"
        names = ", ".join(f"{i['quantity']} × {i['name']}" for i in m["items"])
        return self._finish_cart_change(turn, f"Your usual from **{m['restaurant_name']}** (ordered {m['times_ordered']}×): {names}.")

    def _h_track(self, turn: Turn, p: Parsed) -> str:
        res = turn.tools.call("track_order", {})
        return render_order(res.data) if res.ok else res.error["message"]

    def _h_cancel(self, turn: Turn, p: Parsed) -> str:
        cur = turn.tools.call("track_order", {})
        if not cur.ok:
            return cur.error["message"]
        open_orders = [o for o in [cur.data, *cur.data["related_orders"]] if o["can_cancel"]]
        text = turn.text.lower()
        if len(open_orders) > 1 and not any(w in tokens(text) for w in ("both", "all", "everything")):
            words = set(tokens(text))
            named = [o for o in open_orders if set(tokens(o["restaurant_name"])) <= words]
            if len(named) != 1:
                names = " or ".join(f"**{o['restaurant_name']}**" for o in open_orders)
                return f"You have {len(open_orders)} orders on the way. Which one should I cancel: {names}? You can also say \"cancel both orders\"."
            open_orders = named
        replies = []
        for o in open_orders or [cur.data]:
            res = turn.tools.call("cancel_order", {"order_id": o["order_id"]})
            replies.append(
                f"Order **{o['order_id']}** from {o['restaurant_name']} is **CANCELLED**." if res.ok
                else f"I couldn't cancel it: {res.error['message']}"
            )
        return "\n".join(replies)

    def _place(self, turn: Turn) -> str:
        res = turn.tools.call("place_order", {})  # the consent gate injects the confirmation id the user saw
        if res.ok:
            n = 1 + len(res.data["related_orders"])
            title = "Order placed!" if n == 1 else f"Order placed! ({n} restaurants, {n} deliveries)"
            return f"🎉 **{title}**\n" + render_order(res.data) + f"\nThank you{_name(turn)}! I'll keep you posted as it progresses."
        code = res.error["code"]
        if code in ("CONFIRMATION_EXPIRED", "CART_CHANGED"):
            prev = self._preview(turn)
            return "That confirmation is no longer valid, so here is a fresh preview." if prev.ok else res.error["message"]
        return f"I couldn't place the order: {res.error['message']}"
