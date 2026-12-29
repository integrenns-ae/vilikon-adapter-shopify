"""The Vilikon front: the same functions as HTTP paths under /ki/, as Vilikon's standard `vilikon.modul/1` says.

- Every write is `"freigabe": true` in MODULE.json, so the cockpit shows the owner a card first and only their yes
  calls the path, with the header `X-Vilikon-Freigabe`. A write without that header is refused; the same header
  twice does the work once.
- `ki/ereignisse`: articles that newly ran low and orders that wait too long, each only if the owner set a limit.
- `ki/karte`: the dashboard card, within the cockpit's 5 seconds.
- `/`: the picking list as a page to print.
Errors are `{"fehler": "..."}` with a 4xx/5xx status, in plain language.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from .client import ApiError, NotConfigured
from .config import _on
from .guard import Plan
from .service import Service, UserError
from .store import JsonFile

APPROVAL = "x-vilikon-freigabe"
READ_WAIT = 50.0  # the cockpit gives up after 60 seconds; before that it gets a sentence
CARD_WAIT = 4.0
CARD_FRESH = 300.0
EVENT_WINDOW = timedelta(days=3)  # the cockpit counts each event id once, so it may see it several times


class Approvals:
    """The approvals already carried out, so a repeated call with the same card does nothing twice."""

    def __init__(self, service: Service) -> None:
        self.file = JsonFile(service.settings.data_dir, "approvals.json")
        self.lock = asyncio.Lock()

    def get(self, approval: str) -> str | None:
        return self.file.read().get(approval)

    def put(self, approval: str, text: str) -> None:
        self.file.write(dict(list({**self.file.read(), approval: text}.items())[-500:]))


class Events:
    """Remembers what is already reported: an article counts again only after it was above the limit in between."""

    def __init__(self, service: Service) -> None:
        self.s = service
        self.t = service.t
        self.file = JsonFile(service.settings.data_dir, "events.json")

    async def collect(self) -> list[dict]:
        s, state = self.s.settings, self.file.read()
        now = datetime.now(UTC)
        out = [e for e in state.get("events", []) if datetime.fromisoformat(e["at"]) > now - EVENT_WINDOW]
        if s.low_stock:
            low = {a["id"]: a for a in await self.s.stock.low(s.low_stock)}
            new = [a for k, a in low.items() if k not in state.get("low", [])]
            state["low"] = list(low)
            if new:
                lines = "\n".join(f"- {a['name']}: {a['available']}" for a in new[:50])
                out.append(
                    self._event(
                        "low_stock", now, "event_low", {"count": len(new)}, {"limit": s.low_stock, "lines": lines}
                    )
                )
        if s.overdue_days:
            late = await self.s.orders.overdue(s.overdue_days)
            new = [n for n in late if n not in state.get("late", [])]
            state["late"] = late
            if new:
                values = {"days": s.overdue_days, "orders": ", ".join(new[:50])}
                out.append(self._event("overdue_orders", now, "event_overdue", {"count": len(new)}, values))
        state["events"] = out
        self.file.write(state)
        return [{k: v for k, v in e.items() if k != "at"} for e in out]

    def _event(self, kind: str, now: datetime, key: str, head: dict, body: dict) -> dict:
        return {
            "id": f"{kind}-{now:%Y%m%d%H%M%S}",
            "art": kind,
            "titel": self.t(f"{key}_title", **head),
            "text": self.t(f"{key}_text", **body),
            "at": now.isoformat(),
        }


def routes(service: Service) -> list[Route]:
    t, orders, stock, reports, marketing = (
        service.t, service.orders, service.stock, service.reports, service.marketing,
    )  # fmt: skip
    approvals, event_source = Approvals(service), Events(service)
    card_state: dict[str, Any] = {"at": 0.0, "value": None, "task": None}

    def error(e: Exception) -> JSONResponse:
        status = 400 if isinstance(e, UserError | NotConfigured) else 502
        if isinstance(e, ApiError) and e.code == "ACCESS_DENIED":
            status = 403
        return JSONResponse({"fehler": service.explain(e)}, status_code=status)

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def read(call: Callable[[Request], Awaitable[Any]]):
        async def handler(request: Request) -> JSONResponse:
            try:
                async with asyncio.timeout(READ_WAIT):
                    return JSONResponse(await call(request))
            except TimeoutError:
                return JSONResponse({"fehler": t("too_slow")}, status_code=504)
            except Exception as e:
                return error(e)

        return handler

    def write(make: Callable[[Request, dict, str], Awaitable[Plan]]):
        async def handler(request: Request) -> JSONResponse:
            approval = request.headers.get(APPROVAL, "").strip()
            if not approval:
                return JSONResponse({"fehler": t("approval_needed")}, status_code=403)
            async with approvals.lock:  # one after the other, so the same card cannot run twice side by side
                try:
                    done = approvals.get(approval)
                    if done is None:
                        plan = await make(request, await body(request), approval)
                        done = await plan.run()
                        approvals.put(approval, done)
                except Exception as e:
                    return error(e)
            return JSONResponse({"text": done})

        return handler

    def q(request: Request, name: str, default: str = "") -> str:
        return request.query_params.get(name, default)

    def flag(request: Request, name: str) -> bool | None:
        value = q(request, name)
        return _on(value) if value else None

    # ---------- the cockpit's own calls ----------

    async def events(request: Request) -> dict:
        return {"ereignisse": await event_source.collect()}

    async def load_card() -> dict:
        p = await orders.picking_list()
        return {
            "zahl": str(p["order_count"]),
            "text": t("card_text"),
            "ton": "warn" if p["order_count"] else "gut",
            "zeilen": [
                {"text": a["article"][:80], "wert": f"{t.number(a['quantity'])} {a['unit']}".strip()}
                for a in sorted(p["articles"], key=lambda a: -a["quantity"])[:8]
            ],
        }

    async def card(request: Request) -> dict:
        """Within the cockpit's 5 seconds: a slow answer keeps loading and shows next time."""
        if not service.settings.configured:
            return {"zahl": "–", "text": t("card_open"), "ton": "neutral", "zeilen": []}
        if card_state["value"] is None or time.monotonic() - card_state["at"] > CARD_FRESH:
            task = card_state["task"]
            if task is None or task.done():
                task = card_state["task"] = asyncio.create_task(load_card())
            await asyncio.wait({task}, timeout=CARD_WAIT)
            if task.done() and task.exception() is None:
                card_state.update(at=time.monotonic(), value=task.result())
        return card_state["value"] or {"zahl": "–", "text": t("card_later"), "ton": "neutral", "zeilen": []}

    async def page(request: Request) -> HTMLResponse:
        try:
            text = (await orders.picking_list())["text"]
        except Exception as e:
            text = service.explain(e)
        name = escape(t("page_title"))
        return HTMLResponse(
            f'<!doctype html><html lang="{t.lang}"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width"><title>{name}</title>'
            '<link rel="stylesheet" href="/api/kit/farben.css">'
            "<style>body{font-family:system-ui;padding:16px;max-width:60rem}pre{font:inherit;white-space:pre-wrap;"
            "line-height:1.5}@media print{button{display:none}}</style>"
            f'<button onclick="print()">{escape(t("page_print"))}</button><pre>{escape(text)}</pre></html>'
        )

    return [
        Route("/", page),
        Route("/ki/pruefen", read(lambda r: service.check())),
        Route("/ki/ereignisse", read(events)),
        Route("/ki/karte", read(card)),
        Route("/ki/shop", read(lambda r: service.shop_info())),
        # orders
        Route("/ki/orders", read(lambda r: orders.list(q(r, "state"), q(r, "search"), q(r, "limit")))),
        Route("/ki/orders/{order}", read(lambda r: orders.get(r.path_params["order"], bool(flag(r, "address"))))),
        Route("/ki/picking-list", read(lambda r: orders.picking_list(q(r, "location"), flag(r, "paid_only")))),
        Route(
            "/ki/orders/{order}/ship",
            write(
                lambda r, b, a: orders.plan_ship(
                    r.path_params["order"],
                    b.get("tracking_number") or "",
                    b.get("carrier") or "",
                    b.get("tracking_url") or "",
                    b.get("items"),
                    b.get("location") or "",
                    b.get("notify_customer") is True,
                    b.get("allow_unpaid") is True,
                )
            ),
            methods=["POST"],
        ),
        Route(
            "/ki/orders/{order}/tracking",
            write(
                lambda r, b, a: orders.plan_tracking(
                    r.path_params["order"],
                    b.get("tracking_number") or "",
                    b.get("carrier") or "",
                    b.get("tracking_url") or "",
                    b.get("shipment") or "",
                    b.get("notify_customer") is True,
                )
            ),
            methods=["PUT"],
        ),
        Route("/ki/bundles", read(_now(lambda r: orders.bundles.list())), methods=["GET"]),
        Route(
            "/ki/bundles",
            write(lambda r, b, a: orders.bundles.plan_set(b.get("item") or "", b.get("parts"))),
            methods=["PUT"],
        ),
        # stock
        Route(
            "/ki/stock",
            read(lambda r: stock.list(q(r, "search"), q(r, "at_most") or None, q(r, "limit") or None)),
            methods=["GET"],
        ),
        Route(
            "/ki/stock",
            write(
                lambda r, b, a: stock.plan_set(
                    b.get("item") or "",
                    b.get("quantity"),
                    b.get("location") or "",
                    b.get("kind") or "",
                    b.get("expected"),
                )
            ),
            methods=["PUT"],
        ),
        Route(
            "/ki/stock/adjust",
            write(
                lambda r, b, a: stock.plan_adjust(
                    b.get("item") or "", b.get("change"), b.get("location") or "", b.get("reason") or "", a
                )
            ),
            methods=["POST"],
        ),
        # reports
        Route("/ki/reports/sales", read(lambda r: reports.sales(q(r, "start"), q(r, "end"), q(r, "group")))),
        Route(
            "/ki/reports/accounting",
            read(lambda r: reports.accounting(q(r, "start"), q(r, "end"), flag(r, "details") is not False)),
        ),
        Route("/ki/reports/reconcile", read(_reconcile(service, body)), methods=["POST"]),
        # marketing
        Route("/ki/products", read(lambda r: marketing.products(q(r, "search"), q(r, "limit")))),
        Route("/ki/products/{product}", read(lambda r: marketing.product(r.path_params["product"])), methods=["GET"]),
        Route(
            "/ki/products/{product}",
            write(lambda r, b, a: marketing.plan_product(r.path_params["product"], b)),
            methods=["PUT"],
        ),
        Route("/ki/discounts", read(lambda r: marketing.discounts(q(r, "limit"))), methods=["GET"]),
        Route("/ki/discounts", write(lambda r, b, a: marketing.plan_discount(b)), methods=["POST"]),
        Route(
            "/ki/discounts/{discount}/end",
            write(lambda r, b, a: marketing.plan_end_discount(r.path_params["discount"])),
            methods=["POST"],
        ),
        # drafts stay in this tool, so no approval
        Route("/ki/campaigns", read(_now(lambda r: marketing.list_campaigns())), methods=["GET"]),
        Route("/ki/campaigns", read(_campaign(service, body)), methods=["POST"]),
    ]


def _now(call: Callable[[Request], Any]):
    async def handler(request: Request) -> Any:
        return call(request)

    return handler


def _reconcile(service: Service, body):
    async def call(request: Request) -> dict:
        b = await body(request)
        return await service.reports.reconcile(b.get("start") or "", b.get("end") or "", b.get("bookings"))

    return call


def _campaign(service: Service, body):
    async def call(request: Request) -> dict:
        return service.marketing.save_campaign(await body(request))

    return call
