"""Orders, the picking list and shipping.

The picking list is built from Shopify's fulfillment orders, not from the orders: they say what is still to be sent
after partial shipments, returns and edits, and from which location.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from . import queries as q
from .bundles import Bundles
from .client import ApiError
from .guard import Plan
from .service import Service, UserError, gid, limit, phrase, short, title, when

OPEN = ("OPEN", "IN_PROGRESS")
SECURED = ("PAID", "PARTIALLY_REFUNDED", "AUTHORIZED")
KG = {"KILOGRAMS": "1", "GRAMS": "0.001", "POUNDS": "0.45359237", "OUNCES": "0.028349523125"}
STATES = {
    "open": "status:open AND (fulfillment_status:unfulfilled OR fulfillment_status:partial)",
    "unpaid": "status:open AND (financial_status:pending OR financial_status:partially_paid)",
    "all": "",
}


class Orders:
    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.client = service.client
        self.bundles = Bundles(service)

    # ---------- reading ----------

    async def list(self, state: str = "open", search: str = "", count: Any = 50) -> dict:
        state = (state or "open").strip().lower()
        if state not in STATES:
            raise UserError(self.t("order_state", states=", ".join(STATES)))
        parts = [f"({STATES[state]})" if STATES[state] else "", phrase(search) if search.strip() else ""]
        query, wanted, out, more = " AND ".join(p for p in parts if p) or None, limit(count), [], False
        async for o in self.client.pages(q.ORDERS, {"query": query}, size=min(wanted, 50)):
            if len(out) == wanted:
                more = True
                break
            out.append(self._order(o))
        return {"orders": out, "more": more}

    def _order(self, o: dict) -> dict:
        total = o["totalPriceSet"]["shopMoney"]
        return {
            "order": o["name"],
            "id": short(o["id"]),
            "date": o["processedAt"],
            "total": float(total["amount"]),
            "currency": total["currencyCode"],
            "payment": (o["displayFinancialStatus"] or "").lower(),
            "shipping_state": o["displayFulfillmentStatus"].lower(),
            "shipping_method": (o["shippingLine"] or {}).get("title") or "",
            "customer_note": o["note"] or "",
            "tags": o["tags"],
            **({"cancelled": True} if o["cancelledAt"] else {}),
            **({"test": True} if o["test"] else {}),
        }

    async def find(self, order: str) -> str:
        """The id of an order from its number ("1001", "#1001") or its id."""
        wanted = str(order or "").strip().lstrip("#")
        if not wanted:
            raise UserError(self.t("order_missing"))
        full = str(order).strip()
        if full.startswith("gid://"):
            ident = gid("Order", full)
            if ident:
                return ident
        data = await self.client.run(
            q.ORDERS, {"first": 20, "query": f"name:{phrase(wanted)} OR name:{phrase('#' + wanted)}"}
        )
        hits = [
            o["id"] for o in data["orders"]["nodes"] if o["name"].strip().lstrip("#").casefold() == wanted.casefold()
        ]
        if len(hits) != 1:
            raise UserError(self.t("order_unknown", order=wanted))
        return hits[0]

    async def get(self, order: str, address: bool = False) -> dict:
        ident = await self.find(order)
        o = (await self.client.run(q.ORDER, {"id": ident}))["order"]
        lines = [x async for x in self.client.pages(q.ORDER_LINES, {"id": ident})]
        out = {
            **self._order(o),
            "refunded": float(o["totalRefundedSet"]["shopMoney"]["amount"]),
            "lines": [
                {
                    "article": title(x["title"], x["variantTitle"]),
                    "sku": x["sku"] or "",
                    "quantity": x["currentQuantity"],
                    "still_to_send": x["unfulfilledQuantity"],
                    **({"part_of": x["lineItemGroup"]["title"]} if x["lineItemGroup"] else {}),
                    **({"details": _details(x)} if _details(x) else {}),
                }
                for x in lines
            ],
            "shipments": [
                {
                    "id": short(f["id"]),
                    "date": f["createdAt"],
                    "state": f["status"].lower(),
                    "tracking": f["trackingInfo"],
                }
                for f in o["fulfillments"]
            ],
        }
        if address:
            out["address"] = await self._address(ident)
        return out

    async def _address(self, ident: str) -> Any:
        try:
            a = (await self.client.run(q.ORDER_ADDRESS, {"id": ident}))["order"]["shippingAddress"]
        except ApiError as e:
            if e.code != "ACCESS_DENIED":
                raise
            return self.t("address_denied")
        return {k: v for k, v in (a or {}).items() if v} or self.t("address_none")

    # ---------- the picking list ----------

    async def _to_pack(self) -> list[dict]:
        out = []
        async for f in self.client.pages(q.PACK, size=10):
            if f["status"] in ("CLOSED", "CANCELLED", "INCOMPLETE") or f["order"]["test"] or f["order"]["cancelledAt"]:
                continue
            lines = f["lineItems"]["nodes"]
            if f["lineItems"]["pageInfo"]["hasNextPage"]:
                lines = [x async for x in self.client.pages(q.PACK_LINES, {"id": f["id"]})]
            f["lines"] = [x for x in lines if x["remainingQuantity"] > 0 and x["requiresShipping"]]
            if f["lines"]:
                out.append(f)
        return out

    async def picking_list(self, location: str = "", paid_only: bool | None = None) -> dict:
        """Everything that can be packed now: per article for the shelf, per order for the parcel."""
        t, paid_only = self.t, self.s.settings.paid_only if paid_only is None else paid_only
        wanted = (location or self.s.settings.location).strip()
        place = await self.s.location(wanted) if wanted else None
        recipes, articles, orders, held, notes = self.bundles.all(), {}, {}, [], []
        for f in await self._to_pack():
            number = f["order"]["name"]
            if place and (f["assignedLocation"]["location"] or {}).get("id") != place["id"]:
                continue
            if f["status"] not in OPEN:
                held.append({"order": number, "reason": t("held_status")})
                continue
            if paid_only and f["order"]["displayFinancialStatus"] not in SECURED:
                held.append({"order": number, "reason": t("held_unpaid")})
                continue
            entry = orders.setdefault(
                number,
                {
                    "order": number,
                    "date": f["order"]["processedAt"],
                    "shipping_method": (f["deliveryMethod"] or {}).get("presentedName") or "",
                    "pickup": (f["deliveryMethod"] or {}).get("methodType") == "PICK_UP",
                    "customer_note": f["order"]["note"] or "",
                    "articles": [],
                },
            )
            for line in f["lines"]:
                name = title(line["productTitle"], line["variantTitle"])
                variant = (line["variant"] or {}).get("id") or ""
                recipe = recipes.get(variant)
                if not recipe and not line["lineItem"]["lineItemGroup"] and self.bundles.looks_like_one(name):
                    note = t("bundle_without_recipe", name=name)
                    notes += [note] if note not in notes else []
                for part in explode(line, name, variant, recipe):
                    entry["articles"].append({**part, "quantity": plain(part["quantity"])})
                    _add(articles, part, number)
        shelf = [
            {
                "article": a["article"],
                "sku": a["sku"],
                "quantity": plain(a["quantity"]),
                "unit": a["unit"],
                "weight_kg": plain(a["weight"]),
                "orders": {k: plain(v) for k, v in a["orders"].items()},
            }
            for a in sorted(articles.values(), key=lambda a: a["article"].casefold())
        ]
        now = datetime.now(await self.s.zone())
        out = {
            "created": now.isoformat(timespec="minutes"),
            "location": place["name"] if place else "",
            "order_count": len(orders),
            "articles": shelf,
            "orders": sorted(orders.values(), key=lambda o: o["date"]),
            "held_back": held,
            "notices": notes,
        }
        return {**out, "text": self._as_text(out, now)}

    def _as_text(self, p: dict, now: datetime) -> str:
        t = self.t
        lines = [t("pick_title", date=t.date(now.date()), count=p["order_count"])]
        if not p["orders"]:
            lines.append(t("pick_empty"))
        else:
            lines += ["", t("pick_shelf")]
            for a in p["articles"]:
                per = ", ".join(f"{o} ({t.number(n)})" for o, n in a["orders"].items())
                sku = f" [{a['sku']}]" if a["sku"] else ""
                lines.append(f"- {t.amount(a['quantity'], a['unit'], a['article'])}{sku}: {per}")
            lines += ["", t("pick_orders")]
            for o in p["orders"]:
                extra = [x for x in (o["shipping_method"], t("pick_pickup") if o["pickup"] else "") if x]
                lines.append(f"{o['order']}{' (' + ', '.join(extra) + ')' if extra else ''}")
                for a in o["articles"]:
                    more = [x for x in (a["part_of"] and t("pick_part_of", name=a["part_of"]), a["details"]) if x]
                    tail = f" ({'; '.join(more)})" if more else ""
                    lines.append(f"  - {t.amount(a['quantity'], a['unit'], a['article'])}{tail}")
                if o["customer_note"]:
                    lines.append(f"  {t('pick_note')}: {' '.join(o['customer_note'].split())[:500]}")
        if p["held_back"]:
            lines += ["", t("pick_held")] + [f"- {h['order']}: {h['reason']}" for h in p["held_back"]]
        if p["notices"]:
            lines += ["", t("pick_notices")] + [f"- {n}" for n in p["notices"]]
        return "\n".join(lines)

    async def overdue(self, days: int) -> list[str]:
        """Orders that could be packed and have been waiting longer than `days`."""
        before = datetime.now(await self.s.zone()) - timedelta(days=days)
        found = (await self.picking_list())["orders"]
        return [o["order"] for o in found if (when(o["date"]) or before) < before]

    # ---------- shipping ----------

    async def plan_ship(
        self,
        order: str,
        tracking_number: str = "",
        carrier: str = "",
        tracking_url: str = "",
        items: Any = None,
        location: str = "",
        notify_customer: bool = False,
        allow_unpaid: bool = False,
    ) -> Plan:
        t = self.t
        ident = await self.find(order)
        found = [f async for f in self.client.pages(q.ORDER_PACK, {"id": ident}, size=10)]
        ready = [
            f
            for f in found
            if f["status"] in OPEN and any(a["action"] == "CREATE_FULFILLMENT" for a in f["supportedActions"])
        ]
        number = found[0]["order"]["name"] if found else order
        if not ready:
            raise UserError(t("ship_nothing", order=number))
        first = ready[0]["order"]
        if first["cancelledAt"]:
            raise UserError(t("ship_cancelled", order=number))
        if first["displayFinancialStatus"] not in SECURED and not allow_unpaid:
            raise UserError(t("ship_unpaid", order=number))
        places = {(f["assignedLocation"]["location"] or {}).get("id"): f["assignedLocation"]["name"] for f in ready}
        if len(places) > 1:
            if not location:
                raise UserError(t("location_which", names=", ".join(places.values())))
            ready = [f for f in ready if f["assignedLocation"]["name"].casefold() == location.strip().casefold()]
            if not ready:
                raise UserError(t("location_unknown", name=location, names=", ".join(places.values())))
        for f in ready:
            f["lines"] = [
                x async for x in self.client.pages(q.PACK_LINES, {"id": f["id"]}) if x["remainingQuantity"] > 0
            ]
        chosen, text = self._choose(ready, items)
        tracking = self._tracking(tracking_number, carrier, tracking_url)
        body: dict[str, Any] = {"lineItemsByFulfillmentOrder": chosen, "notifyCustomer": bool(notify_customer)}
        if tracking:
            body["trackingInfo"] = tracking
        info = {
            "order": number,
            "items": text,
            "tracking": tracking_number or t("ship_no_tracking"),
            "mail": t("ship_mail" if notify_customer else "ship_no_mail"),
        }

        async def run() -> str:
            await self.client.change(q.SHIP, {"fulfillment": body})
            return t("ship_done", **info)

        return Plan(t("ship_preview", **info), run)

    def _choose(self, ready: list[dict], items: Any) -> tuple[list[dict], str]:
        """Which lines go out. Without `items` everything left; else exactly these, never more than is left."""
        t = self.t
        lines = [(f, x) for f in ready for x in f["lines"]]
        take: list[tuple[dict, dict, int]] = []
        if not items:
            take = [(f, x, x["remainingQuantity"]) for f, x in lines]
        elif not isinstance(items, list):
            raise UserError(t("ship_items"))
        else:
            left = {x["id"]: x["remainingQuantity"] for _, x in lines}
            for item in items:
                sku = str((item or {}).get("sku") or "").strip() if isinstance(item, dict) else ""
                count = item.get("quantity") if isinstance(item, dict) else None
                if not sku or not isinstance(count, int) or isinstance(count, bool) or count < 1:
                    raise UserError(t("ship_items"))
                for f, x in lines:
                    if count and sku.casefold() in ((x["sku"] or "").casefold(), short((x["variant"] or {}).get("id"))):
                        part = min(count, left[x["id"]])
                        if part:
                            take.append((f, x, part))
                            left[x["id"]] -= part
                            count -= part
                if count:
                    raise UserError(t("ship_too_many", sku=sku))
        by_order: dict[str, dict[str, int]] = {}
        for f, x, n in take:
            per = by_order.setdefault(f["id"], {})
            per[x["id"]] = per.get(x["id"], 0) + n
        chosen = [
            {"fulfillmentOrderId": k, "fulfillmentOrderLineItems": [{"id": i, "quantity": n} for i, n in v.items()]}
            for k, v in by_order.items()
        ]
        return chosen, ", ".join(f"{n} × {title(x['productTitle'], x['variantTitle'])}" for _, x, n in take)

    def _tracking(self, number: str, carrier: str, url: str) -> dict:
        number, carrier, url = str(number or "").strip(), str(carrier or "").strip(), str(url or "").strip()
        if url and (urlsplit(url).scheme != "https" or not urlsplit(url).netloc):
            raise UserError(self.t("ship_url"))
        if (url or carrier) and not number:
            raise UserError(self.t("ship_number"))
        return {k: v[:300] for k, v in (("number", number), ("company", carrier), ("url", url)) if v}

    async def plan_tracking(
        self, order: str, tracking_number: str, carrier: str = "", tracking_url: str = "",
        shipment: str = "", notify_customer: bool = False,
    ) -> Plan:  # fmt: skip
        """Put the tracking number on a parcel already marked as shipped, or correct it."""
        t = self.t
        tracking = self._tracking(tracking_number, carrier, tracking_url)
        if not tracking:
            raise UserError(t("ship_number"))
        o = (await self.client.run(q.ORDER, {"id": await self.find(order)}))["order"]
        sent = [f for f in o["fulfillments"] if f["status"] == "SUCCESS"]
        if shipment:
            sent = [f for f in sent if short(f["id"]) == short(shipment)]
        if not sent:
            raise UserError(t("tracking_none", order=o["name"]))
        if len(sent) > 1:
            raise UserError(t("tracking_which", order=o["name"], ids=", ".join(short(f["id"]) for f in sent)))
        old = ", ".join(x["number"] or "" for x in sent[0]["trackingInfo"]) or "–"
        info = {
            "order": o["name"],
            "old": old,
            "new": tracking["number"],
            "mail": t("ship_mail" if notify_customer else "ship_no_mail"),
        }

        async def run() -> str:
            values = {"id": sent[0]["id"], "tracking": tracking, "notify": bool(notify_customer)}
            await self.client.change(q.SET_TRACKING, values, retry=not notify_customer)
            return t("tracking_done", **info)

        return Plan(t("tracking_preview", **info), run)


# ---------- helpers ----------


def _details(line: dict) -> str:
    """What the buyer chose for this line (an engraving, a date). Shopify hides keys that start with "_"."""
    return ", ".join(
        f"{a['key']}: {a['value']}" for a in line["customAttributes"] if a["value"] and a["key"][:1] != "_"
    )


def explode(line: dict, name: str, variant: str, recipe: dict | None) -> Iterable[dict]:
    """A line as what lies on the shelf: the article itself, or the parts of its recipe."""
    count = Decimal(line["remainingQuantity"])
    inner = line["lineItem"]
    if not recipe:
        w = line["weight"] or {}
        yield {
            "article": name,
            "sku": line["sku"] or "",
            "id": variant,
            "quantity": count,
            "unit": "",
            "weight_kg": plain(Decimal(str(w.get("value") or 0)) * Decimal(KG.get(w.get("unit"), "0")) * count),
            "part_of": (inner["lineItemGroup"] or {}).get("title") or "",
            "details": _details(inner),
        }
        return
    for p in recipe["parts"]:
        yield {
            "article": p["name"],
            "sku": p["sku"],
            "id": p["id"],
            "quantity": count * Decimal(str(p["quantity"])),
            "unit": p["unit"],
            "weight_kg": 0,
            "part_of": name,
            "details": _details(inner),
        }


def _add(articles: dict, part: dict, number: str) -> None:
    key = (part["id"] or part["sku"] or part["article"].casefold(), part["unit"].casefold())
    a = articles.setdefault(
        key,
        {
            "article": part["article"],
            "sku": part["sku"],
            "unit": part["unit"],
            "quantity": Decimal(0),
            "weight": Decimal(0),
            "orders": {},
        },
    )
    a["quantity"] += part["quantity"]
    a["weight"] += Decimal(str(part["weight_kg"]))
    a["orders"][number] = a["orders"].get(number, Decimal(0)) + part["quantity"]


def plain(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else round(float(value), 3)
