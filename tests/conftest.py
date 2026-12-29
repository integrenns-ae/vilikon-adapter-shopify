"""A stand-in store. It runs every query against the used part of Shopify's real schema (tests/schema.graphql, written
by tools/schema.py), so a wrong field, argument or variable fails here as it would at Shopify. All data is invented."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from graphql import build_schema, graphql_sync, parse, validate

from shopify_adapter.config import Settings
from shopify_adapter.service import Service

SCHEMA = build_schema((Path(__file__).parent / "schema.graphql").read_text(encoding="utf-8"))
TODAY = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)


def ago(days: float) -> str:
    return (TODAY - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def eur(amount) -> dict:
    return {"shopMoney": {"amount": f"{amount}", "currencyCode": "EUR"}}


def tax(rate, amount) -> dict:
    return {"ratePercentage": rate, "priceSet": eur(amount)}


def variant(n: int, product: str, sku: str, stock: int | None, name: str = "Default Title", price="10.00") -> dict:
    levels = [
        {
            "location": {"id": "gid://shopify/Location/501", "name": "Lager Nord"},
            "quantities": [
                {"name": "available", "quantity": stock or 0},
                {"name": "on_hand", "quantity": (stock or 0) + 2},
                {"name": "committed", "quantity": 2},
            ],
        }
    ]
    return {
        "id": f"gid://shopify/ProductVariant/{n}",
        "title": name,
        "sku": sku,
        "price": price,
        "product": {"id": f"gid://shopify/Product/{n + 1000}", "title": product, "status": "ACTIVE"},
        "inventoryItem": {
            "id": f"gid://shopify/InventoryItem/{n + 5000}",
            "tracked": stock is not None,
            "inventoryLevels": levels,
        },
    }


VARIANTS = [
    variant(101, "Bergkäse", "KAE-1", 20, "250 g"),
    variant(102, "Honig", "HON-1", 3),
    variant(103, "Genusspaket", "PAK-1", None, price="39.00"),
    variant(104, "Holzbrett", "BRE-1", 8),
]
BY_SKU = {v["sku"]: v for v in VARIANTS}


def line(n: int, sku: str, count: int, price: str, rate=7, taxed="0", off="0", current=None, **more) -> dict:
    v = BY_SKU[sku]
    return {
        "id": f"gid://shopify/LineItem/{n}",
        "title": v["product"]["title"],
        "variantTitle": v["title"],
        "sku": sku,
        "quantity": count,
        "currentQuantity": count if current is None else current,
        "unfulfilledQuantity": count,
        "requiresShipping": True,
        "customAttributes": [],
        "lineItemGroup": None,
        "variant": {"id": v["id"]},
        "product": {"id": v["product"]["id"]},
        "originalTotalSet": eur(price),
        "discountAllocations": [{"allocatedAmountSet": eur(off)}] if off != "0" else [],
        "taxLines": [tax(rate, taxed)],
        **more,
    }


def order(n: int, days: float, lines: list[dict], total: str, taxed: str, paid="PAID", **more) -> dict:
    place = {"name": "Lager Nord", "location": {"id": "gid://shopify/Location/501"}}
    o = {
        "id": f"gid://shopify/Order/{n}",
        "name": f"#{n}",
        "createdAt": ago(days),
        "processedAt": ago(days),
        "updatedAt": ago(days),
        "cancelledAt": None,
        "closedAt": None,
        "test": False,
        "note": None,
        "tags": [],
        "taxesIncluded": True,
        "displayFinancialStatus": paid,
        "displayFulfillmentStatus": "UNFULFILLED",
        "paymentGatewayNames": ["shopify_payments"],
        "totalPriceSet": eur(total),
        "totalTaxSet": eur(taxed),
        "totalRefundedSet": eur("0"),
        "shippingLine": {"title": "DHL Paket"},
        "shippingLines": [{"discountedPriceSet": eur("4.90"), "taxLines": [tax(7, "0.32")]}],
        "lineItems": lines,
        "fulfillments": [],
        "refunds": [],
        "transactions": [],
        "shippingAddress": {"name": "Erika Muster", "address1": "Musterweg 1", "zip": "12345", "city": "Musterstadt"},
        **more,
    }
    o["fulfillmentOrders"] = [
        {
            "id": f"gid://shopify/FulfillmentOrder/{n}",
            "status": "OPEN",
            "createdAt": ago(days),
            "fulfillBy": None,
            "assignedLocation": place,
            "deliveryMethod": {"methodType": "SHIPPING", "presentedName": "DHL Paket"},
            "supportedActions": [{"action": "CREATE_FULFILLMENT"}],
            "order": o,
            "lineItems": [
                {
                    "id": f"gid://shopify/FulfillmentOrderLineItem/{n}{i}",
                    "remainingQuantity": x["currentQuantity"],
                    "productTitle": x["title"],
                    "variantTitle": x["variantTitle"],
                    "sku": x["sku"],
                    "requiresShipping": True,
                    "weight": {"unit": "GRAMS", "value": 250.0},
                    "variant": x["variant"],
                    "lineItem": x,
                }
                for i, x in enumerate(lines)
            ],
        }
    ]
    return o


def orders() -> list[dict]:
    engraving = [{"key": "Gravur", "value": "Zum Jubiläum"}, {"key": "_intern", "value": "x"}]
    back = {
        "id": "gid://shopify/Refund/1",
        "createdAt": ago(1),
        "processedAt": ago(1),
        "totalRefundedSet": eur("10.00"),
        "refundLineItems": [{"totalTaxSet": eur("0.65")}],
        "refundShippingLines": [],
    }
    paid = {
        "id": "gid://shopify/OrderTransaction/1",
        "kind": "SALE",
        "status": "SUCCESS",
        "gateway": "shopify_payments",
        "processedAt": ago(2),
        "test": False,
        "amountSet": eur("29.90"),
        "fees": [{"amount": {"amount": "0.85", "currencyCode": "EUR"}, "taxAmount": {"amount": "0"}}],
    }
    return [
        # 2 cheese (20.00) + honey (10.00) − 5.00 off the whole order + 4.90 shipping = 29.90
        order(
            1001,
            2,
            [
                line(1, "KAE-1", 2, "20.00", taxed="1.09", off="3.33"),
                line(2, "HON-1", 1, "10.00", taxed="0.55", off="1.67"),
            ],
            "29.90",
            "1.96",
            note="Bitte klingeln\n<b>danke</b>",
            transactions=[paid],
        ),
        # one bundle and an engraved board at another tax rate
        order(
            1002,
            1,
            [
                line(3, "PAK-1", 2, "78.00", taxed="5.10"),
                line(4, "BRE-1", 1, "11.90", rate=19, taxed="1.90", customAttributes=engraving),
            ],
            "94.80",
            "7.32",
        ),
        order(1003, 1, [line(5, "KAE-1", 5, "50.00", taxed="3.27")], "54.90", "3.59", paid="PENDING"),
        # older, one of two honeys came back yesterday
        order(
            990,
            40,
            [line(6, "HON-1", 2, "20.00", taxed="1.31", current=1)],
            "24.90",
            "1.63",
            totalRefundedSet=eur("10.00"),
            displayFulfillmentStatus="FULFILLED",
            updatedAt=ago(1),
            refunds=[back],
        ),
        order(1004, 1, [line(7, "KAE-1", 9, "90.00", taxed="5.89")], "94.90", "6.21", test=True),
    ]


class Store:
    """Answers like Shopify: signs in, runs GraphQL over the data, records the changes."""

    def __init__(self) -> None:
        self.orders = orders()
        self.orders[3]["fulfillmentOrders"][0]["status"] = "CLOSED"
        self.variants = deepcopy(VARIANTS)
        self.scopes = [
            "read_orders", "read_products", "write_products", "write_inventory", "read_locations",
            "write_merchant_managed_fulfillment_orders", "write_discounts",
        ]  # fmt: skip
        self.locations = [
            {"id": "gid://shopify/Location/501", "name": "Lager Nord", "isActive": True, "fulfillsOnlineOrders": True}
        ]
        self.changes: list[tuple[str, dict]] = []
        self.signed_in = 0
        self.first_answers: list[httpx.Response | Exception] = []  # served once each before the real answer
        self.user_errors: list[dict] = []
        self.seen: list[tuple[str, dict]] = []
        self.discounts = [
            {
                "id": "gid://shopify/DiscountCodeNode/701",
                "discount": {
                    "__typename": "DiscountCodeBasic",
                    "title": "Herbst",
                    "status": "ACTIVE",
                    "summary": "10 %",
                    "startsAt": ago(5),
                    "endsAt": None,
                    "asyncUsageCount": 4,
                    "usageLimit": None,
                    "codes": [{"code": "HERBST10"}],
                },
            },
            {
                "id": "gid://shopify/DiscountAutomaticNode/702",
                "discount": {"__typename": "DiscountAutomaticBasic", "title": "Automatisch", "status": "ACTIVE",
                             "summary": "5 %", "startsAt": ago(5), "endsAt": None},
            },
        ]  # fmt: skip
        self.product = {
            "id": "gid://shopify/Product/1102",
            "title": "Honig",
            "handle": "honig",
            "status": "ACTIVE",
            "productType": "Feinkost",
            "vendor": "Musterfirma",
            "tags": ["süß"],
            "descriptionHtml": "<p>Alt</p>",
            "updatedAt": ago(9),
            "onlineStoreUrl": None,
            "totalInventory": 3,
            "tracksInventory": True,
            "seo": {"title": None, "description": "Alt"},
            "variants": [{"id": "gid://shopify/ProductVariant/102", "title": "Default Title", "sku": "HON-1",
                          "price": "10.00"}],
            "priceRangeV2": {
                "minVariantPrice": {"amount": "10.00", "currencyCode": "EUR"},
                "maxVariantPrice": {"amount": "10.00", "currencyCode": "EUR"},
            },
        }  # fmt: skip

    # ---------- HTTP ----------

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "muster-shop.myshopify.com"
        if request.url.path == "/admin/oauth/access_token":
            form = parse_qs(request.content.decode())
            if form["client_secret"] != ["geheim"]:
                return httpx.Response(400, json={"error": "invalid_client"})
            self.signed_in += 1
            return httpx.Response(200, json={"access_token": f"token-{self.signed_in}", "expires_in": 86399})
        if self.first_answers:
            answer = self.first_answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        assert request.headers["X-Shopify-Access-Token"] == f"token-{self.signed_in}"
        body = json.loads(request.content)
        document = parse(body["query"])
        assert not validate(SCHEMA, document)
        self.seen.append((document.definitions[0].name.value, body["variables"]))
        result = graphql_sync(
            SCHEMA,
            body["query"],
            root_value=self,
            variable_values=body["variables"],
            field_resolver=self._field,
            type_resolver=lambda value, *_: value["__typename"],
        )
        assert not result.errors, result.errors
        return httpx.Response(200, json={"data": result.data}, headers={"X-Shopify-API-Version": "2026-10"})

    def _field(self, source, info, **args):
        name = info.field_name
        value = getattr(self, f"on_{name}")(**args) if source is self else source.get(name)
        kind = str(info.return_type).rstrip("!")
        if kind.endswith("Connection") and isinstance(value, list):
            start = int(args.get("after") or 0)
            end = start + args["first"]
            return {"nodes": value[start:end], "pageInfo": {"hasNextPage": end < len(value), "endCursor": str(end)}}
        return value

    # ---------- reading ----------

    def on_shop(self):
        return {
            "name": "Musterladen",
            "myshopifyDomain": "muster-shop.myshopify.com",
            "currencyCode": "EUR",
            "ianaTimezone": "Europe/Berlin",
            "taxesIncluded": True,
        }

    def on_currentAppInstallation(self):  # noqa: N802
        return {"accessScopes": [{"handle": s} for s in self.scopes]}

    def on_locations(self, **_):
        return self.locations

    def on_orders(self, query=None, **_):
        found = self.orders
        text = query or ""
        if text.startswith("name:"):
            found = [o for o in found if o["name"].strip("#") in text]
        for field, key in (("processed_at", "processedAt"), ("updated_at", "updatedAt")):
            for part in text.split(" AND "):
                if part.startswith(f"{field}:>="):
                    found = [o for o in found if o[key] >= part.split("'")[1]]
                elif part.startswith(f"{field}:<"):
                    found = [o for o in found if o[key] < part.split("'")[1]]
        return found

    def on_order(self, id):
        return next(o for o in self.orders if o["id"] == id)

    def on_fulfillmentOrders(self, **_):  # noqa: N802
        return [f for o in self.orders for f in o["fulfillmentOrders"]]

    def on_fulfillmentOrder(self, id):  # noqa: N802
        return next(f for f in self.on_fulfillmentOrders() if f["id"] == id)

    def on_productVariants(self, query=None, **_):  # noqa: N802
        if query and query.startswith("sku:"):
            return [v for v in self.variants if v["sku"].casefold() == query[5:-1].casefold()]
        return self.variants

    def on_productVariant(self, id):  # noqa: N802
        return next((v for v in self.variants if v["id"] == id), None)

    def on_products(self, **_):
        return [self.product]

    def on_product(self, id):
        return self.product if id == self.product["id"] else None

    def on_discountNodes(self, **_):  # noqa: N802
        return self.discounts

    # ---------- changing ----------

    def _change(self, name: str, args: dict, **result) -> dict:
        self.changes.append((name, args))
        return {**result, "userErrors": self.user_errors}

    def on_fulfillmentCreate(self, **args):  # noqa: N802
        return self._change("ship", args, fulfillment={"id": "gid://shopify/Fulfillment/1", "status": "SUCCESS"})

    def on_fulfillmentTrackingInfoUpdate(self, **args):  # noqa: N802
        return self._change("tracking", args, fulfillment={"id": "gid://shopify/Fulfillment/1"})

    def on_inventorySetQuantities(self, **args):  # noqa: N802
        return self._change("set", args, inventoryAdjustmentGroup=None)

    def on_inventoryAdjustQuantities(self, **args):  # noqa: N802
        return self._change("adjust", args, inventoryAdjustmentGroup=None)

    def on_productUpdate(self, **args):  # noqa: N802
        return self._change("product", args, product=self.product)

    def on_discountCodeBasicCreate(self, **args):  # noqa: N802
        return self._change("discount", args, codeDiscountNode={"id": "gid://shopify/DiscountCodeNode/9"})

    def on_discountCodeDeactivate(self, **args):  # noqa: N802
        return self._change("end", args, codeDiscountNode={"id": args["id"]})


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def instantly(_):
        return None

    monkeypatch.setattr("shopify_adapter.client.asyncio.sleep", instantly)


@pytest.fixture
def store() -> Store:
    return Store()


@pytest.fixture
def make(store, tmp_path):
    def build(**changes) -> Service:
        base = {
            "shop": "muster-shop",
            "client_id": "id",
            "client_secret": "geheim",
            "bundle_words": ("paket", "box"),
            "data_dir": tmp_path,
            "base_path": "/werkzeug/shopify",
            "ki": True,
        }
        return Service(Settings(**(base | changes)), httpx.MockTransport(store))

    return build


@pytest.fixture
def service(make) -> Service:
    return make()
