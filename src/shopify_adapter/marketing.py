"""Product texts, discount codes and drafts for campaigns.

A campaign is only ever a draft kept here: this adapter has no way to write to the store's customers.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from decimal import Decimal, InvalidOperation
from html import unescape
from typing import Any

from . import queries as q
from .guard import Plan
from .service import Service, UserError, gid, limit, phrase, short
from .store import JsonFile

ALLOWED = re.compile(r"</?(p|br|ul|ol|li|strong|b|em|i|u|h[2-6]|table|thead|tbody|tr|td|th|a|span|div|hr|img)\b", re.I)
ACTIVE_CONTENT = re.compile(
    r"<\s*/?\s*(script|iframe|object|embed|style|form|svg|link|meta)\b|\bon\w+\s*=|javascript:", re.I
)
CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{2,39}")
FIELDS = {"title": 255, "description_html": 60000, "seo_title": 70, "seo_description": 320}
CHANNELS = ("newsletter", "social", "blog", "shop", "print")
KEEP_CAMPAIGNS, KEEP_TEXTS = 200, 200


class Marketing:
    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.client = service.client
        self.campaigns = JsonFile(service.settings.data_dir, "campaigns.json")
        self.previous = JsonFile(service.settings.data_dir, "previous_texts.json")

    # ---------- products ----------

    async def products(self, search: str = "", count: Any = 50) -> dict:
        wanted, out, more = limit(count), [], False
        async for p in self.client.pages(q.PRODUCTS, {"query": phrase(search) if search.strip() else None}):
            if len(out) == wanted:
                more = True
                break
            low, high = p["priceRangeV2"]["minVariantPrice"], p["priceRangeV2"]["maxVariantPrice"]
            out.append(
                {
                    "id": short(p["id"]),
                    "title": p["title"],
                    "state": p["status"].lower(),
                    "type": p["productType"],
                    "tags": p["tags"],
                    "price_from": float(low["amount"]),
                    "price_to": float(high["amount"]),
                    "currency": low["currencyCode"],
                    "stock": p["totalInventory"] if p["tracksInventory"] else None,
                    "url": p["onlineStoreUrl"] or "",
                }
            )
        return {"products": out, "more": more}

    async def _product(self, product: str) -> dict:
        ident = gid("Product", product)
        found = (await self.client.run(q.PRODUCT, {"id": ident}))["product"] if ident else None
        if not found:
            raise UserError(self.t("product_unknown", id=str(product)[:40]))
        return found

    async def product(self, product: str) -> dict:
        p = await self._product(product)
        before = self.previous.read().get(p["id"])
        return {
            **_texts(p),
            "id": short(p["id"]),
            "state": p["status"].lower(),
            "type": p["productType"],
            "vendor": p["vendor"],
            "url": p["onlineStoreUrl"] or "",
            "variants": [
                {"title": v["title"], "sku": v["sku"] or "", "price": float(v["price"])} for v in p["variants"]["nodes"]
            ],
            **({"before_last_change": before} if before else {}),
        }

    async def plan_product(self, product: str, values: dict) -> Plan:
        """Only the texts and tags named in `values` change; what stood there before is kept here."""
        t, p = self.t, await self._product(product)
        old, new = _texts(p), {}
        for field, longest in FIELDS.items():
            if values.get(field) is None:
                continue
            text = str(values[field]).strip()
            if len(text) > longest:
                raise UserError(t("text_long", field=t(f"field_{field}"), max=longest))
            if field == "title" and not text:
                raise UserError(t("title_empty"))
            if field == "description_html":
                self._check_html(text)
            elif "<" in text and ACTIVE_CONTENT.search(text):
                raise UserError(t("html_active"))
            new[field] = text
        if values.get("tags") is not None:
            tags = values["tags"]
            if not isinstance(tags, list) or len(tags) > 100:
                raise UserError(t("tags_list"))
            new["tags"] = sorted({str(x).strip()[:255] for x in tags if str(x).strip()}, key=str.casefold)
        changed = {k: v for k, v in new.items() if v != old[k]}
        if not changed:
            raise UserError(t("product_same", name=p["title"]))
        body: dict[str, Any] = {"id": p["id"]}
        names = {"title": "title", "description_html": "descriptionHtml", "tags": "tags"}
        body |= {names[k]: v for k, v in changed.items() if k in names}
        if "seo_title" in changed or "seo_description" in changed:
            body["seo"] = {
                "title": new.get("seo_title", old["seo_title"]),
                "description": new.get("seo_description", old["seo_description"]),
            }
        fields = ", ".join(t(f"field_{k}") for k in changed)
        lines = "\n".join(f"{t(f'field_{k}')}: {_glimpse(old[k])} → {_glimpse(v)}" for k, v in changed.items())

        async def run() -> str:
            kept = self.previous.read()
            kept.pop(p["id"], None)
            kept[p["id"]] = {**{k: old[k] for k in changed}, "changed_at": datetime.now(UTC).isoformat("T", "seconds")}
            self.previous.write(dict(list(kept.items())[-KEEP_TEXTS:]))
            await self.client.change(q.UPDATE_PRODUCT, {"product": body}, retry=True)
            return t("product_done", name=p["title"], fields=fields)

        return Plan(t("product_preview", name=p["title"], lines=lines), run)

    def _check_html(self, text: str) -> None:
        """Formatting only: a product page runs in every visitor's browser."""
        if ACTIVE_CONTENT.search(unescape(text)):
            raise UserError(self.t("html_active"))
        for tag in re.findall(r"<\s*/?\s*[a-zA-Z][^>\s/]*", text):
            if not ALLOWED.match(re.sub(r"\s", "", tag)):
                raise UserError(self.t("html_tag", tag=tag.strip("</ ")[:20]))

    # ---------- discounts ----------

    async def discounts(self, count: Any = 50) -> dict:
        wanted, out, more = limit(count), [], False
        async for d in self.client.pages(q.DISCOUNTS, size=25):
            x = d["discount"]
            if len(out) == wanted:
                more = True
                break
            out.append(
                {
                    "id": short(d["id"]),
                    "title": x.get("title") or x["__typename"],
                    "state": (x.get("status") or "").lower(),
                    "summary": x.get("summary") or "",
                    "codes": [c["code"] for c in (x.get("codes") or {}).get("nodes") or []],
                    "from": x.get("startsAt"),
                    "until": x.get("endsAt"),
                    **({"used": x["asyncUsageCount"], "limit": x["usageLimit"]} if "asyncUsageCount" in x else {}),
                }
            )
        return {"discounts": out, "more": more}

    async def plan_discount(self, v: dict) -> Plan:
        t = self.t
        code = str(v.get("code") or "").strip().upper()
        if not CODE.fullmatch(code):
            raise UserError(t("discount_code"))
        percent, amount = self._number(v.get("percent")), self._number(v.get("amount"))
        if (percent is None) == (amount is None):
            raise UserError(t("discount_value"))
        currency = (await self.s.shop())["currencyCode"]
        if percent is not None:
            if not 0 < percent <= 100:
                raise UserError(t("discount_value"))
            value, label = {"percentage": float(percent / 100)}, f"{t.number(percent)} %"
        else:
            if amount <= 0:
                raise UserError(t("discount_value"))
            value = {"discountAmount": {"amount": str(amount), "appliesOnEachItem": False}}
            label = t.money(amount, currency)
        zone, today = await self.s.zone(), await self.s.today()
        first = self.s.day(v["start"]) if v.get("start") else today
        if not v.get("end"):
            raise UserError(t("discount_end"))
        last = self.s.day(v["end"])
        if last < first or last < today:
            raise UserError(t("period_order"))
        products = v.get("products") or []
        if not isinstance(products, list) or len(products) > 100:
            raise UserError(t("discount_products"))
        found = [await self._product(str(x)) for x in products]
        body: dict[str, Any] = {
            "title": str(v.get("title") or code).strip()[:120],
            "code": code,
            "startsAt": datetime.combine(first, clock.min, zone).astimezone(UTC).isoformat(),
            "endsAt": (datetime.combine(last + timedelta(days=1), clock.min, zone) - timedelta(seconds=1))
            .astimezone(UTC)
            .isoformat(),
            "context": {"all": "ALL"},
            "customerGets": {
                "value": value,
                "items": {"products": {"productsToAdd": [p["id"] for p in found]}} if found else {"all": True},
            },
            "appliesOncePerCustomer": bool(v.get("once_per_customer", True)),
        }
        extra = [", ".join(p["title"] for p in found) if found else t("discount_all")]
        least = self._number(v.get("minimum_order"))
        if least:
            if least < 0:
                raise UserError(t("discount_value"))
            body["minimumRequirement"] = {"subtotal": {"greaterThanOrEqualToSubtotal": str(least)}}
            extra.append(t("discount_minimum", amount=t.money(least, currency)))
        if v.get("usage_limit"):
            uses = self._number(v["usage_limit"])
            if uses is None or uses < 1 or uses != uses.to_integral_value():
                raise UserError(t("whole_number"))
            body["usageLimit"] = int(uses)
            extra.append(t("discount_uses", count=int(uses)))
        if body["appliesOncePerCustomer"]:
            extra.append(t("discount_once"))
        info = {"code": code, "value": label, "start": t.date(first), "end": t.date(last), "extra": "; ".join(extra)}

        async def run() -> str:
            await self.client.change(q.CREATE_DISCOUNT, {"discount": body})
            return t("discount_done", **info)

        return Plan(t("discount_preview", **info), run)

    async def plan_end_discount(self, discount: str) -> Plan:
        t, ident = self.t, short(gid("DiscountCodeNode", short(discount)))
        found = None
        if ident:
            async for d in self.client.pages(q.DISCOUNTS, size=25):
                if short(d["id"]) == ident:
                    found = d["discount"]
                    break
        if not found or not found["__typename"].startswith("DiscountCode"):
            raise UserError(t("discount_unknown", id=str(discount)[:40]))
        if found["status"] == "EXPIRED":
            raise UserError(t("discount_over", name=found["title"]))

        async def run() -> str:
            await self.client.change(q.END_DISCOUNT, {"id": f"gid://shopify/DiscountCodeNode/{ident}"}, retry=True)
            return t("discount_ended", name=found["title"])

        return Plan(t("discount_end_preview", name=found["title"]), run)

    def _number(self, value: Any) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            number = Decimal(str(value).replace(",", "."))
        except InvalidOperation:
            raise UserError(self.t("discount_value")) from None
        if not number.is_finite():
            raise UserError(self.t("discount_value"))
        return number

    # ---------- campaign drafts ----------

    def list_campaigns(self) -> dict:
        found = [{"id": k, **v} for k, v in self.campaigns.read().items()]
        return {"campaigns": found[::-1], "text": self.t("campaign_note")}

    def save_campaign(self, v: dict) -> dict:
        """A new draft, or with `id` a new version of an existing one. Nothing leaves this adapter."""
        t, channel = self.t, str(v.get("channel") or "newsletter").strip().lower()
        if channel not in CHANNELS:
            raise UserError(t("campaign_channel", channels=", ".join(CHANNELS)))
        text = str(v.get("text") or "").strip()
        if not text or len(text) > 20000:
            raise UserError(t("campaign_text"))
        known, ident = self.campaigns.read(), str(v.get("id") or "").strip()
        if ident and ident not in known:
            raise UserError(t("campaign_unknown", id=ident[:20]))
        ident = ident or f"k-{secrets.token_hex(3)}"
        known.pop(ident, None)
        known[ident] = {
            "title": str(v.get("title") or v.get("subject") or channel).strip()[:120],
            "channel": channel,
            "subject": str(v.get("subject") or "").strip()[:200],
            "text": text,
            "discount_code": str(v.get("discount_code") or "").strip()[:40],
            "saved_at": datetime.now(UTC).isoformat("T", "seconds"),
        }
        self.campaigns.write(dict(list(known.items())[-KEEP_CAMPAIGNS:]))
        return {"id": ident, "text": t("campaign_saved", title=known[ident]["title"])}


# ---------- helpers ----------


def _texts(p: dict) -> dict:
    return {
        "title": p["title"],
        "description_html": p["descriptionHtml"] or "",
        "seo_title": p["seo"]["title"] or "",
        "seo_description": p["seo"]["description"] or "",
        "tags": sorted(p["tags"], key=str.casefold),
    }


def _glimpse(value: Any) -> str:
    text = ", ".join(value) if isinstance(value, list) else re.sub(r"<[^>]+>", " ", str(value))
    text = " ".join(text.split())
    return f"„{text[:160]}{'…' if len(text) > 160 else ''}“" if text else "–"
