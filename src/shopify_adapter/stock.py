"""Stock per article and location: reading, setting after a count, adding and removing."""

from __future__ import annotations

import uuid
from typing import Any

from . import queries as q
from .guard import Plan
from .service import Service, UserError, gid, limit, phrase, short, title

KINDS = ("on_hand", "available")
REASONS = ("correction", "received", "restock", "damaged", "shrinkage", "promotion", "quality_control")
MAX_QUANTITY = 1_000_000


class Stock:
    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.client = service.client

    def _article(self, v: dict) -> dict:
        levels = {
            x["location"]["id"]: {
                "location": x["location"]["name"],
                **{i["name"]: i["quantity"] for i in x["quantities"]},
            }
            for x in v["inventoryItem"]["inventoryLevels"]["nodes"]
        }
        return {
            "id": v["id"],
            "name": title(v["product"]["title"], v["title"]),
            "sku": v["sku"] or "",
            "price": float(v["price"]),
            "active": v["product"]["status"] == "ACTIVE",
            "tracked": v["inventoryItem"]["tracked"],
            "inventory_item": v["inventoryItem"]["id"],
            "available": sum(x.get("available", 0) for x in levels.values()),
            "levels": levels,
        }

    async def find(self, item: str) -> dict:
        """One article by its number (SKU) or its variant id."""
        wanted = str(item or "").strip()
        if not wanted:
            raise UserError(self.t("article_missing"))
        found = [
            self._article(v)
            async for v in self.client.pages(q.STOCK, {"query": f"sku:{phrase(wanted)}"})
            if (v["sku"] or "").strip().casefold() == wanted.casefold()
        ]
        if not found and gid("ProductVariant", wanted):
            v = (await self.client.run(q.VARIANT, {"id": gid("ProductVariant", wanted)}))["productVariant"]
            found = [self._article(v)] if v else []
        if not found:
            raise UserError(self.t("article_unknown", item=wanted))
        if len(found) > 1:
            names = ", ".join(f"{a['name']} ({short(a['id'])})" for a in found[:10])
            raise UserError(self.t("article_twice", item=wanted, names=names))
        return found[0]

    async def list(self, search: str = "", at_most: Any = None, count: Any = 100) -> dict:
        """Articles with their stock; `at_most` keeps tracked articles with that many or fewer available."""
        ceiling = None if at_most in (None, "") else self._whole(at_most, negative=True)
        wanted, out, more = limit(count, 100), [], False
        async for v in self.client.pages(q.STOCK, {"query": phrase(search) if search.strip() else None}):
            a = self._article(v)
            if ceiling is not None and (not a["tracked"] or not a["active"] or a["available"] > ceiling):
                continue
            if len(out) == wanted:
                more = True
                break
            out.append(
                {
                    "article": a["name"],
                    "sku": a["sku"],
                    "id": short(a["id"]),
                    "price": a["price"],
                    "active": a["active"],
                    "stock_kept": a["tracked"],
                    "available": a["available"] if a["tracked"] else None,
                    "locations": list(a["levels"].values()) if a["tracked"] else [],
                }
            )
        return {"articles": out, "more": more}

    async def low(self, threshold: int) -> list[dict]:
        found = [self._article(v) async for v in self.client.pages(q.STOCK, {"query": "product_status:active"})]
        return [a for a in found if a["tracked"] and a["active"] and a["available"] <= threshold]

    async def _level(self, item: str, location: str) -> tuple[dict, dict, dict]:
        article, place = await self.find(item), await self.s.location(location)
        if not article["tracked"]:
            raise UserError(self.t("stock_untracked", name=article["name"]))
        level = article["levels"].get(place["id"])
        if level is None:
            raise UserError(self.t("stock_not_there", name=article["name"], location=place["name"]))
        return article, place, level

    def _whole(self, value: Any, negative: bool = False) -> int:
        try:
            number = int(str(value).strip())
        except ValueError:
            raise UserError(self.t("whole_number")) from None
        if isinstance(value, bool) or abs(number) > MAX_QUANTITY or (number < 0 and not negative):
            raise UserError(self.t("whole_number"))
        return number

    async def plan_set(
        self, item: str, quantity: Any, location: str = "", kind: str = "on_hand", expected: Any = None
    ) -> Plan:
        """The counted number. `expected` is what the proposal was based on: if it no longer holds, nothing changes."""
        t, kind = self.t, (kind or "on_hand").strip().lower()
        if kind not in KINDS:
            raise UserError(t("stock_kind", kinds=", ".join(KINDS)))
        number = self._whole(quantity)
        article, place, level = await self._level(item, location)
        old = level[kind]
        if expected not in (None, "") and self._whole(expected, negative=True) != old:
            raise UserError(t("stock_expected", name=article["name"], old=old, expected=expected))
        info = {
            "name": article["name"],
            "location": place["name"],
            "old": old,
            "new": number,
            "kind": t(f"kind_{kind}"),
        }

        async def run() -> str:
            if old == number:
                return t("stock_same", **info)
            change = {
                "inventoryItemId": article["inventory_item"],
                "locationId": place["id"],
                "quantity": number,
                "changeFromQuantity": old,
            }
            body = {"name": kind, "reason": "correction", "quantities": [change]}
            await self.client.change(q.SET_STOCK, {"input": body, "key": str(uuid.uuid4())}, retry=True)
            return t("stock_done", **info)

        return Plan(t("stock_preview", **info), run)

    async def plan_adjust(self, item: str, change: Any, location: str = "", reason: str = "", key: str = "") -> Plan:
        """Add or take away. `key` names the approval, so that a repeat after a lost answer does not count twice."""
        t, reason = self.t, (reason or "correction").strip().lower()
        if reason not in REASONS:
            raise UserError(t("stock_reason", reasons=", ".join(REASONS)))
        delta = self._whole(change, negative=True)
        if not delta:
            raise UserError(t("whole_number"))
        article, place, level = await self._level(item, location)
        info = {
            "name": article["name"],
            "location": place["name"],
            "change": f"{delta:+d}",
            "old": level["available"],
            "new": level["available"] + delta,
        }
        once = str(uuid.uuid5(uuid.NAMESPACE_URL, f"vilikon-adapter-shopify:{key}") if key else uuid.uuid4())

        async def run() -> str:
            entry = {
                "inventoryItemId": article["inventory_item"],
                "locationId": place["id"],
                "delta": delta,
                "changeFromQuantity": None,  # a difference is right whatever was sold in between
            }
            body = {"name": "available", "reason": reason, "changes": [entry]}
            await self.client.change(q.ADJUST_STOCK, {"input": body, "key": once}, retry=True)
            return t("adjust_done", **info)

        return Plan(t("adjust_preview", **info), run)
