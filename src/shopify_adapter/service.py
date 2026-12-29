"""What both fronts share: the store itself, its clock, locations and articles, and errors as plain sentences.

The four areas build on it: orders.py (orders, picking list, shipping), stock.py, reports.py and marketing.py.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from . import queries as q
from .client import ApiError, NotConfigured, ShopifyClient, Unreachable
from .config import API_VERSION, Settings
from .texts import Texts

MAX_LIMIT = 250
HISTORY_DAYS = 60  # without read_all_orders Shopify only shows orders of the last 60 days
CACHE_S = 600

# what each area needs; a write scope includes reading
SCOPES = {
    "orders": ("read_orders", "read_merchant_managed_fulfillment_orders", "read_products"),
    "shipping": ("write_merchant_managed_fulfillment_orders",),
    "stock": ("read_products", "read_inventory", "read_locations"),
    "stock_changes": ("write_inventory",),
    "reports": ("read_orders",),
    "marketing": ("read_products", "read_discounts"),
    "marketing_changes": ("write_products", "write_discounts"),
}


class UserError(ValueError):
    """Something the caller can put right; the text says what."""


class Service:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        from .marketing import Marketing
        from .orders import Orders
        from .reports import Reports
        from .stock import Stock

        self.settings = settings
        self.t = Texts(settings.lang)
        self.client = ShopifyClient(settings, transport)
        self._cache: dict[str, tuple[float, Any]] = {}
        self.stock = Stock(self)
        self.orders = Orders(self)
        self.reports = Reports(self)
        self.marketing = Marketing(self)

    # ---------- the store ----------

    async def _cached(self, key: str, load) -> Any:
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
        value = await load()
        self._cache[key] = (time.monotonic(), value)
        return value

    async def shop(self) -> dict:
        """Name, currency, time zone and the granted scopes."""

        async def load() -> dict:
            data = await self.client.run(q.SHOP)
            scopes = {s["handle"] for s in (data.get("currentAppInstallation") or {}).get("accessScopes") or []}
            return {**data["shop"], "scopes": scopes}

        return await self._cached("shop", load)

    async def shop_info(self) -> dict:
        shop = await self.shop()
        return {
            "name": shop["name"],
            "address": shop["myshopifyDomain"],
            "currency": shop["currencyCode"],
            "time_zone": shop["ianaTimezone"],
            "prices_include_tax": shop["taxesIncluded"],
            "locations": [x["name"] for x in await self.locations()],
            "missing_scopes": missing(shop["scopes"]),
            "orders_older_than_60_days": "read_all_orders" in shop["scopes"],
        }

    async def zone(self) -> ZoneInfo:
        try:
            return ZoneInfo((await self.shop())["ianaTimezone"])
        except ZoneInfoNotFoundError:
            return ZoneInfo("UTC")

    async def today(self) -> date:
        return datetime.now(await self.zone()).date()

    async def period(self, start: str, end: str) -> tuple[date, date, datetime, datetime]:
        """First and last day (both included, in the store's time zone) and the same as UTC times [from, until)."""
        zone = await self.zone()
        last = self.day(end) if end else await self.today()
        first = self.day(start) if start else last - timedelta(days=29)
        if first > last:
            raise UserError(self.t("period_order"))
        if (last - first).days > 366:
            raise UserError(self.t("period_long"))
        begin = datetime.combine(first, clock.min, zone).astimezone(UTC)
        until = datetime.combine(last + timedelta(days=1), clock.min, zone).astimezone(UTC)
        return first, last, begin, until

    def day(self, value: str) -> date:
        try:
            return date.fromisoformat(str(value).strip()[:10])
        except ValueError:
            raise UserError(self.t("bad_date", value=str(value)[:20])) from None

    async def history_gap(self, first: date) -> bool:
        """True if part of the period lies further back than Shopify lets this app look."""
        if "read_all_orders" in (await self.shop())["scopes"]:
            return False
        return first < await self.today() - timedelta(days=HISTORY_DAYS)

    async def locations(self) -> list[dict]:
        async def load() -> list[dict]:
            return [x async for x in self.client.pages(q.LOCATIONS) if x["isActive"]]

        return await self._cached("locations", load)

    async def location(self, name: str = "") -> dict:
        """The named location, else the one from the settings, else the only one there is."""
        found = await self.locations()
        wanted = (name or self.settings.location).strip()
        if wanted:
            hits = [x for x in found if wanted.casefold() == x["name"].casefold() or wanted == x["id"]]
            if len(hits) == 1:
                return hits[0]
            raise UserError(self.t("location_unknown", name=wanted, names=", ".join(x["name"] for x in found)))
        if len(found) == 1:
            return found[0]
        raise UserError(self.t("location_which", names=", ".join(x["name"] for x in found)))

    # ---------- connection ----------

    async def check(self) -> dict:
        """One sentence: connected, and what is not switched on yet."""
        shop = await self.shop()
        lacking = missing(shop["scopes"])
        parts = [self.t("check_ok", shop=shop["name"])]
        if lacking:
            areas = [self.t(f"area_{a}") for a, need in SCOPES.items() if any(x in lacking for x in need)]
            parts.append(self.t("check_scopes", areas=", ".join(areas), scopes=", ".join(lacking)))
        if "read_orders" not in lacking:
            await self.client.run(q.ORDERS, {"first": 1})  # fails without access to protected customer data
        served = self.client.served_version
        if served and served != API_VERSION:
            parts.append(self.t("check_version", version=API_VERSION))
        return {"ok": True, "text": " ".join(parts)}

    def explain(self, e: Exception) -> str:
        t = self.t
        if isinstance(e, UserError):
            return str(e)
        if isinstance(e, NotConfigured):
            return t("not_configured")
        if isinstance(e, Unreachable):
            return t("unreachable")
        if isinstance(e, ApiError):
            text = "; ".join(m for m in e.messages if m)[:300]
            if e.code in ("SHOP_NOT_PERMITTED", "SIGN_IN_FAILED"):
                return t(e.code.lower())
            if e.code == "ACCESS_DENIED":
                protected = "protected" in text.lower() or "not approved" in text.lower()
                return t("protected_data") if protected else t("access_denied", text=text)
            if e.code == "THROTTLED" or e.status == 429:
                return t("throttled")
            if e.code == "CHANGE_FROM_QUANTITY_STALE":
                return t("stock_changed_meanwhile")
            if e.status == 401:
                return t("sign_in_failed")
            if e.status == 404:
                return t("shop_not_found")
            if e.status in (402, 423):
                return t("shop_locked")
            if e.status != 200:
                return t("shopify_down", status=e.status)
            return t("shopify_says", text=text or e.code)
        return t("unexpected", error=type(e).__name__)


# ---------- helpers ----------


def missing(scopes: set[str]) -> list[str]:
    need = dict.fromkeys(s for group in SCOPES.values() for s in group)
    return [s for s in need if s not in scopes and s.replace("read_", "write_", 1) not in scopes]


def phrase(value: Any) -> str:
    """A value inside Shopify's search syntax: always one quoted phrase, never an operator."""
    text = re.sub(r"[\x00-\x1f]", " ", str(value)).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text.strip()[:200]}"'


def gid(kind: str, value: Any) -> str:
    """The id Shopify expects, from a plain number or a full id of the same kind; "" for anything else."""
    text = str(value or "").strip()
    m = re.fullmatch(rf"(?:gid://shopify/{kind}/)?(\d{{3,20}})", text)
    return f"gid://shopify/{kind}/{m[1]}" if m else ""


def short(full: str | None) -> str:
    return str(full or "").rsplit("/", 1)[-1]


def when(value: str | None) -> datetime | None:
    if not value:
        return None
    found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def limit(value: Any, default: int = 50) -> int:
    try:
        return max(1, min(int(value or default), MAX_LIMIT))
    except (TypeError, ValueError):
        return default


def title(product: str | None, variant: str | None) -> str:
    """Shopify calls the only variant of a product "Default Title"."""
    extra = "" if not variant or variant == "Default Title" else f" – {variant}"
    return f"{product or '?'}{extra}"
