"""Revenue and the figures for bookkeeping. Read only; amounts in the store's currency.

A sale counts on the day the order was placed, a refund in `accounting` on the day it was paid back. Test orders never
count. Amounts are calculated with Decimal and rounded once, at the end.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Any

from . import queries as q
from .service import Service, UserError, title, when

GROUPS = ("product", "part", "day", "week", "month")
MAX_ORDERS = 3000
MAX_ACCOUNTING = 500  # each needs a query of its own
CENT = Decimal("0.01")
TOLERANCE = Decimal("0.02")


class Reports:
    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.client = service.client

    async def _orders(self, query: str, most: int) -> list[dict]:
        out = []
        async for o in self.client.pages(q.SALES, {"query": query}, size=25):
            if o["test"]:
                continue
            if len(out) == most:
                raise UserError(self.t("report_too_many", max=most))
            if o["lineItems"]["pageInfo"]["hasNextPage"]:
                o["lines"] = [x async for x in self.client.pages(q.SALES_LINES, {"id": o["id"]})]
            else:
                o["lines"] = o["lineItems"]["nodes"]
            out.append(o)
        return out

    # ---------- revenue ----------

    async def sales(self, start: str = "", end: str = "", group: str = "product") -> dict:
        t, group = self.t, (group or "product").strip().lower()
        if group not in GROUPS:
            raise UserError(t("report_group", groups=", ".join(GROUPS)))
        first, last, begin, until = await self.s.period(start, end)
        zone, shop = await self.s.zone(), await self.s.shop()
        query = f"processed_at:>='{_utc(begin)}' AND processed_at:<'{_utc(until)}'"
        orders = [o for o in await self._orders(query, MAX_ORDERS) if not o["cancelledAt"]]
        recipes = self.s.orders.bundles.all()
        rows: dict[str, dict] = {}
        total = defaultdict(Decimal)
        for o in orders:
            day = when(o["processedAt"]).astimezone(zone).date()
            total["refunded"] += money(o["totalRefundedSet"])
            for line in o["lines"]:
                sold, kept = line["quantity"], line["currentQuantity"]
                share = Decimal(kept) / Decimal(sold) if sold else Decimal(0)
                net, tax = _net_and_tax(line, line_price(line), o["taxesIncluded"])
                net, tax = net * share, tax * share
                total["net"] += net
                total["tax"] += tax
                variant = (line["variant"] or {}).get("id") or ""
                name = title(line["title"], line["variantTitle"])
                if group == "part":
                    for key, label, count, unit in _parts(recipes.get(variant), variant, name, line["sku"], kept):
                        row = rows.setdefault(key, {"article": label, "unit": unit, "quantity": Decimal(0)})
                        row["quantity"] += count
                    continue
                key, label = {
                    "product": (variant or name, {"article": name, "sku": line["sku"] or ""}),
                    "day": (str(day), {"day": str(day)}),
                    "week": ("{}-W{:02d}".format(*day.isocalendar()[:2]), {}),
                    "month": (f"{day:%Y-%m}", {}),
                }[group]
                row = rows.setdefault(
                    key,
                    {
                        **(label or {group: key}),
                        "quantity": 0,
                        "returned": 0,
                        "net": Decimal(0),
                        "gross": Decimal(0),
                        "ids": set(),
                    },
                )
                row["quantity"] += kept
                row["returned"] += sold - kept
                row["net"] += net
                row["gross"] += net + tax
                row["ids"].add(o["id"])
        found = list(rows.values())
        if group == "product":
            found.sort(key=lambda r: -r["gross"])
        elif group == "part":
            found.sort(key=lambda r: -r["quantity"])
        else:
            found = [rows[k] for k in sorted(rows)]
        out = []
        for r in found:
            ids = r.pop("ids", None)
            out.append({k: _out(v) for k, v in r.items()} | ({"orders": len(ids)} if ids is not None else {}))
        return {
            "from": str(first),
            "to": str(last),
            "currency": shop["currencyCode"],
            "group": group,
            "rows": out,
            "totals": {
                "orders": len(orders),
                "goods_net": _out(total["net"]),
                "goods_gross": _out(total["net"] + total["tax"]),
                "refunded": _out(total["refunded"]),
            },
            "notices": [t("report_sales_note")] + ([t("report_history")] if await self.s.history_gap(first) else []),
        }

    # ---------- bookkeeping ----------

    async def _accounting(self, start: str, end: str) -> dict:
        t = self.t
        first, last, begin, until = await self.s.period(start, end)
        zone = await self.s.zone()
        # A refund changes `updated_at`, so this finds older orders with a refund in the period as well.
        found = await self._orders(f"updated_at:>='{_utc(begin)}' AND processed_at:<'{_utc(until)}'", MAX_ACCOUNTING)
        gate = asyncio.Semaphore(5)

        async def flow(o: dict) -> dict:
            async with gate:
                return (await self.client.run(q.MONEY_FLOW, {"id": o["id"]}))["order"]

        flows = await asyncio.gather(*(flow(o) for o in found))
        sales, refunds, notices = [], [], [t("report_accounting_note")]
        rates: dict[Decimal, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        fees: dict[str, Decimal] = defaultdict(Decimal)
        for o, f in zip(found, flows, strict=True):
            placed = when(o["processedAt"])
            if begin <= placed < until:
                gross, tax = money(o["totalPriceSet"]), money(o["totalTaxSet"])
                explained, per_rate = Decimal(0), defaultdict(lambda: [Decimal(0), Decimal(0)])
                parts = [(x, line_price(x)) for x in o["lines"]]
                parts += [(x, money(x["discountedPriceSet"])) for x in f["shippingLines"]["nodes"]]
                for part, price in parts:
                    net, part_tax = _net_and_tax(part, price, o["taxesIncluded"])
                    rate = sum((Decimal(str(x["ratePercentage"] or 0)) for x in part["taxLines"]), Decimal(0))
                    per_rate[rate.normalize()][0] += net
                    per_rate[rate.normalize()][1] += part_tax
                    explained += net + part_tax
                for rate, (net, part_tax) in per_rate.items():
                    rates[rate]["net"] += net
                    rates[rate]["tax"] += part_tax
                other = gross - explained
                sales.append(
                    {
                        "order": o["name"],
                        "date": str(placed.astimezone(zone).date()),
                        "gross": _out(gross),
                        "tax": _out(tax),
                        "by_rate": {
                            _rate(r): {"net": _out(n), "tax": _out(x)} for r, (n, x) in sorted(per_rate.items())
                        },
                        **({"other": _out(other)} if abs(other) > TOLERANCE else {}),
                        "payment": ", ".join(o["paymentGatewayNames"]),
                        "payment_state": (o["displayFinancialStatus"] or "").lower(),
                        **({"cancelled": True} if o["cancelledAt"] else {}),
                    }
                )
            for r in f["refunds"]:
                paid_back = when(r["processedAt"] or r["createdAt"])
                amount = money(r["totalRefundedSet"])
                if not (begin <= paid_back < until) or not amount:
                    continue
                tax = sum((money(x["totalTaxSet"]) for x in r["refundLineItems"]["nodes"]), Decimal(0))
                tax += sum((money(x["taxAmountSet"]) for x in r["refundShippingLines"]["nodes"]), Decimal(0))
                if r["refundLineItems"]["pageInfo"]["hasNextPage"]:
                    notices.append(t("report_refund_long", order=o["name"]))
                refunds.append(
                    {
                        "order": o["name"],
                        "date": str(paid_back.astimezone(zone).date()),
                        "gross": _out(amount),
                        "tax_on_items": _out(tax),
                    }
                )
            for x in f["transactions"]:
                paid = when(x["processedAt"])
                if x["status"] == "SUCCESS" and not x["test"] and paid and begin <= paid < until:
                    for fee in x["fees"]:
                        fees[x["gateway"] or "?"] += Decimal(fee["amount"]["amount"])
        if any("other" in x for x in sales):
            notices.append(t("report_other"))
        if await self.s.history_gap(first):
            notices.append(t("report_history"))
        gross = sum((Decimal(str(x["gross"])) for x in sales), Decimal(0))
        back = sum((Decimal(str(x["gross"])) for x in refunds), Decimal(0))
        return {
            "from": str(first),
            "to": str(last),
            "currency": (await self.s.shop())["currencyCode"],
            "sales": sorted(sales, key=lambda x: (x["date"], x["order"])),
            "refunds": sorted(refunds, key=lambda x: (x["date"], x["order"])),
            "totals": {
                "orders": len(sales),
                "gross": _out(gross),
                "refunded": _out(back),
                "remaining": _out(gross - back),
                "by_rate": {_rate(r): {"net": _out(v["net"]), "tax": _out(v["tax"])} for r, v in sorted(rates.items())},
                "payment_fees": {k: _out(v) for k, v in fees.items()},
            },
            "notices": notices,
        }

    async def accounting(self, start: str = "", end: str = "", details: bool = True) -> dict:
        out = await self._accounting(start, end)
        if not details:
            del out["sales"], out["refunds"]
        return out

    async def reconcile(self, start: str, end: str, bookings: Any) -> dict:
        """Compare the store with what the bookkeeping has. `bookings`: [{"reference", "amount"}], gross, refunds
        negative. An order matches when the bookings that name it add up to its total, or to its total less refunds."""
        t = self.t
        if not isinstance(bookings, list) or not bookings:
            raise UserError(t("bookings_missing"))
        rows = []
        for b in bookings:
            try:
                ref, amount = str(b["reference"]), Decimal(str(b["amount"]))
            except (TypeError, KeyError, ArithmeticError):
                raise UserError(t("bookings_missing")) from None
            if not amount.is_finite():
                raise UserError(t("bookings_missing"))
            rows.append({"reference": ref[:200], "amount": amount, "orders": []})
        report = await self._accounting(start, end)
        back: dict[str, Decimal] = defaultdict(Decimal)
        for r in report["refunds"]:
            back[r["order"]] += Decimal(str(r["gross"]))
        amounts = {s["order"]: Decimal(str(s["gross"])) for s in report["sales"]}
        for number in back:
            amounts.setdefault(number, Decimal(0))  # placed earlier, paid back now
        patterns = {n: re.compile(rf"(?<![\w-]){re.escape(n.lstrip('#'))}(?![\w-])", re.I) for n in amounts}
        for row in rows:
            row["orders"] = [n for n, p in patterns.items() if p.search(row["reference"])]
        booked: dict[str, list[Decimal]] = defaultdict(list)
        for row in rows:
            if len(row["orders"]) == 1:
                booked[row["orders"][0]].append(row["amount"])
        several = {n for row in rows if len(row["orders"]) > 1 for n in row["orders"]}
        ok, absent, different = 0, [], []
        for number, gross in amounts.items():
            if number in several:
                continue
            net_of_refunds = gross - back[number]
            if number not in booked:
                if gross or net_of_refunds:
                    absent.append({"order": number, "gross": _out(gross), "refunded": _out(back[number])})
                continue
            total = sum(booked[number], Decimal(0))
            if min(abs(total - gross), abs(total - net_of_refunds)) <= TOLERANCE:
                ok += 1
                if back[number] and abs(total - gross) <= TOLERANCE:
                    different.append(_difference(number, gross, back[number], total, t("refund_not_booked")))
                    ok -= 1
            else:
                different.append(_difference(number, gross, back[number], total, t("amount_differs")))
        return {
            "from": report["from"],
            "to": report["to"],
            "currency": report["currency"],
            "matching": ok,
            "not_booked": absent,
            "different": different,
            "several_orders_in_one_booking": [_booking(r) for r in rows if len(r["orders"]) > 1],
            "not_in_store": [_booking(r) for r in rows if not r["orders"]],
            "notices": report["notices"],
        }


# ---------- helpers ----------


def money(value: dict | None) -> Decimal:
    return Decimal(value["shopMoney"]["amount"]) if value else Decimal(0)


def line_price(line: dict) -> Decimal:
    """What the line cost after every discount. Shopify's own `discountedTotalSet` leaves out discounts on the whole
    order; the allocations contain them."""
    off = sum((money(d["allocatedAmountSet"]) for d in line["discountAllocations"]), Decimal(0))
    return money(line["originalTotalSet"]) - off


def _net_and_tax(part: dict, price: Decimal, included: bool) -> tuple[Decimal, Decimal]:
    tax = sum((money(x["priceSet"]) for x in part["taxLines"]), Decimal(0))
    return (price - tax if included else price), tax


def _parts(recipe: dict | None, variant: str, name: str, sku: str | None, count: int):
    if not recipe:
        yield f"{variant or name}|", name, Decimal(count), ""
        return
    for p in recipe["parts"]:
        key = f"{p['id'] or p['name'].casefold()}|{p['unit'].casefold()}"
        yield key, p["name"], Decimal(count) * Decimal(str(p["quantity"])), p["unit"]


def _difference(number: str, gross: Decimal, back: Decimal, booked: Decimal, reason: str) -> dict:
    return {
        "order": number,
        "gross": _out(gross),
        "refunded": _out(back),
        "booked": _out(booked),
        "reason": reason,
    }


def _booking(row: dict) -> dict:
    return {"reference": row["reference"], "amount": _out(row["amount"])}


def _utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _rate(rate: Decimal) -> str:
    return f"{rate:f}%"


def _out(value: Any) -> Any:
    return float(value.quantize(CENT)) + 0.0 if isinstance(value, Decimal) else value
