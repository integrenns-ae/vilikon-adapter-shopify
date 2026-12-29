import pytest
from conftest import ago

from shopify_adapter.service import UserError

PARTS = [
    {"sku": "KAE-1", "quantity": 1},
    {"sku": "HON-1", "quantity": 2},
    {"name": "Speck", "quantity": 0.5, "unit": "kg"},
]


async def recipe(service):
    await (await service.orders.bundles.plan_set("PAK-1", PARTS)).run()


async def test_picking_list_adds_up_articles_and_breaks_bundles_open(service):
    await recipe(service)
    p = await service.orders.picking_list()
    found = {a["article"]: (a["quantity"], a["unit"], a["orders"]) for a in p["articles"]}
    assert found == {
        "Bergkäse – 250 g": (4, "", {"#1001": 2, "#1002": 2}),
        "Honig": (5, "", {"#1001": 1, "#1002": 4}),
        "Speck": (1, "kg", {"#1002": 1}),
        "Holzbrett": (1, "", {"#1002": 1}),
    }
    assert p["order_count"] == 2 and p["notices"] == []
    assert p["held_back"] == [{"order": "#1003", "reason": "noch nicht bezahlt"}]  # and the test order never shows
    assert "Gravur: Zum Jubiläum" in p["text"] and "_intern" not in p["text"]
    assert "- 1 kg Speck: #1002 (1)" in p["text"]


async def test_a_bundle_without_contents_is_pointed_out(service):
    p = await service.orders.picking_list()
    assert len(p["notices"]) == 1 and "Genusspaket" in p["notices"][0]
    assert {a["article"] for a in p["articles"]} >= {"Genusspaket"}


async def test_bundles_split_by_shopify_are_not_split_again(service, store):
    await recipe(service)
    part = store.orders[0]["fulfillmentOrders"][0]["lineItems"][0]
    part["lineItem"]["lineItemGroup"] = {"title": "Geschenkbox", "quantity": 1}
    p = await service.orders.picking_list()
    first = p["orders"][0]["articles"][0]
    assert first["article"] == "Bergkäse – 250 g" and first["part_of"] == "Geschenkbox"


async def test_partly_shipped_orders_only_list_the_rest(service, store):
    store.orders[0]["fulfillmentOrders"][0]["lineItems"][0]["remainingQuantity"] = 0
    p = await service.orders.picking_list()
    assert [a["article"] for a in p["orders"][0]["articles"]] == ["Honig"]


async def test_unpaid_orders_when_the_owner_wants_them(make):
    p = await make(paid_only=False).orders.picking_list()
    assert p["order_count"] == 3


async def test_long_orders_are_read_completely(service, store):
    f = store.orders[0]["fulfillmentOrders"][0]
    f["lineItems"] = [{**f["lineItems"][1], "id": f"gid://shopify/FulfillmentOrderLineItem/9{i:03}"} for i in range(95)]
    p = await service.orders.picking_list()
    assert next(a for a in p["articles"] if a["article"] == "Honig")["quantity"] == 95


async def test_bundle_rules(service, store):
    with pytest.raises(UserError):
        await service.orders.bundles.plan_set("PAK-1", [{"sku": "PAK-1", "quantity": 1}])
    with pytest.raises(UserError):
        await service.orders.bundles.plan_set("PAK-1", [{"sku": "GIBTSNICHT", "quantity": 1}])
    with pytest.raises(UserError):
        await service.orders.bundles.plan_set("PAK-1", [{"name": "Speck", "quantity": 0}])
    await recipe(service)
    with pytest.raises(UserError):  # the cheese is a part already
        await service.orders.bundles.plan_set("KAE-1", [{"name": "x", "quantity": 1}])
    await (await service.orders.bundles.plan_set("PAK-1", [])).run()
    assert service.orders.bundles.list() == {"bundles": []}


async def test_order_details_and_address_only_on_request(service, store):
    o = await service.orders.get("1001")
    assert o["order"] == "#1001" and o["total"] == 29.9 and "address" not in o
    assert not any(name == "OrderAddress" for name, _ in store.seen)
    assert (await service.orders.get("#1001", address=True))["address"]["city"] == "Musterstadt"
    with pytest.raises(UserError):
        await service.orders.get("100")  # a part of a number is not that order


async def test_shipping_everything_left(service, store):
    plan = await service.orders.plan_ship("1001", "0034", "DHL")
    assert store.changes == [] and "2 × Bergkäse" in plan.preview and "keine Mail" in plan.preview
    await plan.run()
    name, args = store.changes[0]
    f = args["fulfillment"]
    assert name == "ship" and f["notifyCustomer"] is False and f["trackingInfo"] == {"number": "0034", "company": "DHL"}
    lines = f["lineItemsByFulfillmentOrder"][0]["fulfillmentOrderLineItems"]
    assert [x["quantity"] for x in lines] == [2, 1]


async def test_shipping_a_part(service, store):
    await (await service.orders.plan_ship("1001", items=[{"sku": "KAE-1", "quantity": 1}])).run()
    lines = store.changes[0][1]["fulfillment"]["lineItemsByFulfillmentOrder"][0]["fulfillmentOrderLineItems"]
    assert lines == [{"id": "gid://shopify/FulfillmentOrderLineItem/10010", "quantity": 1}]
    with pytest.raises(UserError):
        await service.orders.plan_ship("1001", items=[{"sku": "KAE-1", "quantity": 3}])


async def test_what_cannot_be_shipped(service, store):
    with pytest.raises(UserError, match="nicht bezahlt"):
        await service.orders.plan_ship("1003")
    await service.orders.plan_ship("1003", allow_unpaid=True)
    with pytest.raises(UserError, match="nichts mehr"):
        await service.orders.plan_ship("990")
    with pytest.raises(UserError):
        await service.orders.plan_ship("1001", "1", tracking_url="http://unsicher.example")


async def test_tracking_number_afterwards(service, store):
    with pytest.raises(UserError):
        await service.orders.plan_tracking("1001", "42")
    sent = {"id": "gid://shopify/Fulfillment/7", "status": "SUCCESS", "createdAt": ago(1), "trackingInfo": []}
    store.orders[0]["fulfillments"] = [sent]
    await (await service.orders.plan_tracking("1001", "42")).run()
    assert store.changes[0][1]["trackingInfoInput"] == {"number": "42"}


async def test_overdue(service):
    assert "#1001" in await service.orders.overdue(1)
    assert await service.orders.overdue(5) == []
