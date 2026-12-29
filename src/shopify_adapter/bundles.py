"""What is inside a bundle, as the owner approved it.

Bundles made with Shopify's own bundle function arrive in an order already split into their parts. Everything else
("gift box", sold as one article) needs a recipe, kept here: per article its parts with quantity and unit.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from .guard import Plan
from .service import Service, UserError
from .store import JsonFile

MAX_PARTS = 40


class Bundles:
    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.file = JsonFile(service.settings.data_dir, "bundles.json")

    def all(self) -> dict[str, dict]:
        return self.file.read()

    def list(self) -> dict:
        return {"bundles": [{"id": k, **v} for k, v in self.all().items()]}

    def looks_like_one(self, name: str) -> bool:
        words = name.casefold()
        return any(w in words for w in self.s.settings.bundle_words)

    async def plan_set(self, item: str, parts: Any) -> Plan:
        """`parts` replaces the whole recipe; an empty list removes it."""
        t = self.t
        variant = await self.s.stock.find(item)
        name, known = variant["name"], self.all()
        if not isinstance(parts, list) or len(parts) > MAX_PARTS:
            raise UserError(t("bundle_parts"))
        if not parts:
            if variant["id"] not in known:
                raise UserError(t("bundle_unknown", name=name))

            async def remove() -> str:
                now = self.all()
                now.pop(variant["id"], None)
                self.file.write(now)
                return t("bundle_removed", name=name)

            return Plan(t("bundle_remove_preview", name=name), remove)
        if any(p.get("id") == variant["id"] for b in known.values() for p in b["parts"]):
            raise UserError(t("bundle_nested", name=name))
        clean = [await self._part(p, variant["id"], known) for p in parts]
        text = ", ".join(self.t.amount(Decimal(str(p["quantity"])), p["unit"], p["name"]) for p in clean)

        async def run() -> str:
            now = self.all()
            now[variant["id"]] = {"name": name, "sku": variant["sku"], "parts": clean}
            self.file.write(now)
            return t("bundle_saved", name=name, parts=text)

        return Plan(t("bundle_preview", name=name, parts=text), run)

    async def _part(self, part: Any, own: str, known: dict) -> dict:
        t = self.t
        if not isinstance(part, dict):
            raise UserError(t("bundle_parts"))
        try:
            quantity = Decimal(str(part.get("quantity", 1)).replace(",", "."))
        except InvalidOperation:
            raise UserError(t("bundle_parts")) from None
        name, sku = str(part.get("name") or "").strip()[:120], str(part.get("sku") or "").strip()[:80]
        if not quantity.is_finite() or not 0 < quantity <= 10000 or not (name or sku):
            raise UserError(t("bundle_parts"))
        ident = ""
        if sku:  # a part that is an article of its own counts together with single sales of that article
            found = await self.s.stock.find(sku)
            ident, name, sku = found["id"], found["name"], found["sku"]
            if ident == own or ident in known:
                raise UserError(t("bundle_nested", name=name))
        unit = str(part.get("unit") or "").strip()[:20]
        return {"id": ident, "name": name, "sku": sku, "quantity": float(quantity), "unit": unit}
