import httpx
import pytest

from shopify_adapter.client import ApiError
from shopify_adapter.service import UserError


async def test_list_and_low(service):
    found = (await service.stock.list(at_most=5))["articles"]
    assert [(a["article"], a["available"]) for a in found] == [("Honig", 3)]
    assert (await service.stock.list())["articles"][2]["available"] is None  # Shopify keeps no stock for the bundle


async def test_set_compares_with_what_was_there(service, store):
    plan = await service.stock.plan_set("hon-1", 12, expected=5)
    assert "im Lager 5 → 12" in plan.preview
    await plan.run()
    change = store.changes[0][1]["input"]
    assert change["name"] == "on_hand" and change["quantities"][0]["changeFromQuantity"] == 5
    with pytest.raises(UserError, match="hat sich geändert"):
        await service.stock.plan_set("HON-1", 12, expected=9)


async def test_same_number_changes_nothing(service, store):
    await (await service.stock.plan_set("HON-1", 5)).run()
    assert store.changes == []


async def test_adjust_is_the_same_change_when_repeated(service, store):
    for _ in range(2):
        await (await service.stock.plan_adjust("HON-1", -1, reason="damaged", key="karte-1")).run()
    await (await service.stock.plan_adjust("HON-1", -1, reason="damaged", key="karte-2")).run()
    keys = [v["key"] for n, v in store.seen if n == "AdjustStock"]
    assert keys[0] == keys[1] != keys[2]
    assert store.changes[0][1]["input"]["changes"][0]["changeFromQuantity"] is None


async def test_refusals(service, store):
    for item, number in (("PAK-1", 1), ("NIX", 1), ("HON-1", -1), ("HON-1", "1.5"), ("HON-1", True)):
        with pytest.raises(UserError):
            await service.stock.plan_set(item, number)
    store.locations.append({**store.locations[0], "id": "gid://shopify/Location/502", "name": "Laden"})
    service._cache.clear()
    with pytest.raises(UserError, match="Welcher Standort"):
        await service.stock.plan_set("HON-1", 1)
    with pytest.raises(UserError, match="nicht geführt"):
        await service.stock.plan_set("HON-1", 1, "Laden")


async def test_shopifys_own_refusal_becomes_a_sentence(service, store):
    store.user_errors = [{"code": "CHANGE_FROM_QUANTITY_STALE", "field": None, "message": "stale"}]
    with pytest.raises(ApiError) as e:
        await (await service.stock.plan_set("HON-1", 9)).run()
    assert "nichts überschrieben" in service.explain(e.value)


async def test_a_lost_answer_is_only_repeated_where_shopify_recognises_it(service, store):
    plan = await service.stock.plan_adjust("HON-1", 1)
    store.first_answers = [httpx.ReadTimeout("x")]
    await plan.run()
    assert len(store.changes) == 1
    ship = await service.orders.plan_ship("1001")
    store.first_answers = [httpx.ReadTimeout("x")]
    with pytest.raises(Exception) as e:
        await ship.run()
    assert "nicht erreichbar" in service.explain(e.value) and len(store.changes) == 1
