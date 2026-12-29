"""Connection, the Vilikon paths, MCP, and that manifest, texts and code belong together."""

import asyncio
import json
import re
import sys
from pathlib import Path

import httpx
import pytest

from shopify_adapter import mcp_server
from shopify_adapter.app import http_app
from shopify_adapter.client import ApiError
from shopify_adapter.config import Settings, shop_handle
from shopify_adapter.texts import SENTENCES

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import manifest  # noqa: E402

MODULE = json.loads((ROOT / "MODULE.json").read_text(encoding="utf-8"))
APPROVED = {"X-Vilikon-Freigabe": "karte-1"}


def web(service) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(http_app(service.settings, service)), base_url="http://t")


# ---------- connection ----------


def test_the_secret_only_goes_to_a_myshopify_address():
    for text in (
        "muster-shop",
        "https://Muster-Shop.myshopify.com/admin",
        "admin.shopify.com/store/muster-shop/orders",
    ):
        assert shop_handle(text) == "muster-shop"
    for text in ("", "shop.example.com", "boese.example/x.myshopify.com", "a b", "x@y", "a#b"):
        assert shop_handle(text) == ""
    s = Settings.from_env({"SHOPIFY_CLIENT_SECRET": "geheim", "SHOPIFY_ACCESS_TOKEN": "geheim"})
    assert "geheim" not in repr(s) and not s.configured


async def test_token_is_kept_and_renewed_once(service, store):
    await service.shop()
    await service.orders.list()
    assert store.signed_in == 1
    store.first_answers = [httpx.Response(401, json={"errors": "expired"})]
    await service.orders.list()
    assert store.signed_in == 2


async def test_check_names_what_is_missing(service, store):
    assert (await service.check())["text"] == "Verbunden mit Musterladen."
    store.scopes.remove("write_inventory")
    service._cache.clear()
    text = (await service.check())["text"]
    assert "Bestand ändern" in text and "write_inventory" in text


async def test_throttling_and_too_expensive_pages(service, store):
    cost = {"requestedQueryCost": 500, "throttleStatus": {"currentlyAvailable": 100, "restoreRate": 100}}
    busy = {"errors": [{"message": "Throttled", "extensions": {"code": "THROTTLED"}}], "extensions": {"cost": cost}}
    big = {"errors": [{"message": "too much", "extensions": {"code": "MAX_COST_EXCEEDED"}}]}
    store.first_answers = [httpx.Response(200, json=busy), httpx.Response(200, json=big), httpx.Response(502)]
    assert len((await service.orders.list("all", count=20))["orders"]) == 5
    assert store.seen[-1][1]["first"] == 10


@pytest.mark.parametrize(
    ("answer", "part"),
    [
        (httpx.Response(200, json={"errors": [{"message": "This app is not approved to access the Order object",
                                               "extensions": {"code": "ACCESS_DENIED"}}]}), "geschützte Kundendaten"),
        (httpx.Response(200, json={"data": {"shop": None}, "errors": [{"message": "needs read_products",
                                               "extensions": {"code": "ACCESS_DENIED"}}]}), "Berechtigung"),
        (httpx.Response(404), "keinen Shop"),
        (httpx.Response(402), "gesperrt"),
    ],
)  # fmt: skip
async def test_errors_become_sentences(service, store, answer, part):
    store.first_answers = [answer]
    with pytest.raises(ApiError) as e:
        await service.shop()
    assert part in service.explain(e.value)


async def test_wrong_secret(make):
    s = make(client_secret="falsch")
    with pytest.raises(ApiError) as e:
        await s.shop()
    assert "lehnt den Zugang ab" in s.explain(e.value) and "falsch" not in str(e.value)


async def test_search_words_are_never_operators(service, store):
    await service.orders.list("all", 'x" OR status:any \\')
    assert store.seen[-1][1]["query"] == '"x\\" OR status:any \\\\"'


# ---------- Vilikon ----------


async def test_changes_need_the_approval_and_happen_once(service, store):
    async with web(service) as c:
        body = {"item": "HON-1", "change": 5, "reason": "received"}
        assert (await c.post("/ki/stock/adjust", json=body)).status_code == 403 and store.changes == []
        first = await c.post("/ki/stock/adjust", json=body, headers=APPROVED)
        again = await c.post("/ki/stock/adjust", json=body, headers=APPROVED)
        assert first.json() == again.json() and "+5" in first.json()["text"] and len(store.changes) == 1


async def test_a_failed_change_can_be_tried_again(service, store):
    async with web(service) as c:
        store.user_errors = [{"code": None, "field": None, "message": "Nein"}]
        r = await c.post("/ki/orders/1001/ship", json={}, headers=APPROVED)
        assert r.status_code == 502 and "Nein" in r.json()["fehler"]
        store.user_errors = []
        assert (await c.post("/ki/orders/1001/ship", json={}, headers=APPROVED)).status_code == 200


async def test_every_function_of_the_manifest_answers(service, store):
    examples = {"order": "1001", "product": "1102", "discount": "701"}
    async with web(service) as c:
        for f in MODULE["funktionen"]:
            path = "/" + re.sub(r"\{(\w+)\}", lambda m: examples[m[1]], f["pfad"])
            r = await c.request(f["methode"], path, json={} if f["methode"] != "GET" else None)
            if f.get("freigabe"):
                assert r.status_code == 403, f["name"]
            else:
                assert r.status_code == 200 or (f["methode"] == "POST" and r.status_code == 400), (f["name"], r.text)
        writes = {f["name"] for f in MODULE["funktionen"] if f["methode"] != "GET" and not f.get("freigabe")}
        assert writes == {"reconcile", "save_campaign"} and store.changes == []


async def test_card_page_and_script_safety(service, store):
    async with web(service) as c:
        card = (await c.get("/ki/karte")).json()
        assert card["zahl"] == "2" and len(card["zeilen"]) <= 8 and card["ton"] == "warn"
        page = (await c.get("/")).text
        assert "&lt;b&gt;danke" in page and "<b>danke" not in page


async def test_card_before_the_access_is_there(make):
    async with web(make(client_secret="")) as c:
        assert (await c.get("/ki/karte")).json()["text"] == "Noch nicht verbunden"
        assert "Client-ID" in (await c.get("/ki/pruefen")).json()["fehler"]


async def test_events_only_when_set_and_only_new_ones(make, store):
    async with web(make()) as c:
        assert (await c.get("/ki/ereignisse")).json() == {"ereignisse": []}
    async with web(make(low_stock=5, overdue_days=1)) as c:
        first = (await c.get("/ki/ereignisse")).json()["ereignisse"]
        assert [e["art"] for e in first] == ["low_stock", "overdue_orders"]
        assert "Honig: 3" in first[0]["text"] and "#1001" in first[1]["text"]
        assert (await c.get("/ki/ereignisse")).json()[
            "ereignisse"
        ] == first  # same ids, so the cockpit counts them once
        assert {e["art"] for e in first} <= {e["art"] for e in MODULE["ereignisse"]}


async def test_a_slow_report_ends_with_a_sentence(service, monkeypatch):
    async def forever(*_):
        await asyncio.Event().wait()

    monkeypatch.setattr("shopify_adapter.vilikon.READ_WAIT", 0.01)
    monkeypatch.setattr(service.reports, "sales", forever)
    async with web(service) as c:
        r = await c.get("/ki/reports/sales")
        assert r.status_code == 504 and "kürzeren Zeitraum" in r.json()["fehler"]


# ---------- MCP ----------


async def test_mcp_asks_before_it_changes(service, store):
    server = mcp_server.build(service)
    names = {t.name for t in await server.list_tools()}
    assert names == {f["name"] for f in MODULE["funktionen"]} | {"check_connection"}

    async def call(name, args):
        r = await server.call_tool(name, args)
        return json.loads(r.content[0].text)

    args = {"item": "HON-1", "change": 2}
    first = await call("adjust_stock", args)
    assert first["done"] is False and store.changes == []
    wrong = await call("adjust_stock", args | {"change": 3, "confirmation": first["confirmation"]})
    assert wrong["done"] is False and store.changes == []
    assert (await call("adjust_stock", args | {"confirmation": first["confirmation"]}))["done"] is True
    assert "error" in await call("get_order", {"order": "4711"})


# ---------- what belongs together ----------


def test_manifests_are_generated_and_complete():
    for path, text in manifest.files().items():
        assert path.read_text(encoding="utf-8") == text, "run python tools/manifest.py"
    rights = {r["key"] for r in MODULE["rechte"]}
    assert {f["recht"] for f in MODULE["funktionen"]} == rights
    adapter = json.loads((ROOT / "ADAPTER.json").read_text(encoding="utf-8"))
    for files in adapter["languages"].values():
        assert all((ROOT / a).exists() and (ROOT / b).exists() for a, b in files.items())
    known = (ROOT / "src/shopify_adapter/config.py").read_text(encoding="utf-8")
    for name in [c["name"] for c in adapter["credentials"]] + [s["name"] for s in MODULE["einstellungen"]]:
        assert f'"{name}"' in known


def test_briefings_name_every_function():
    for path in ("BRIEFING.md", "vilikon/en/BRIEFING.md"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert [f["name"] for f in MODULE["funktionen"] if f"`{f['name']}`" not in text] == [], path


def test_texts_exist_in_both_languages_with_the_same_values():
    for key, (de, en) in SENTENCES.items():
        assert de and en and set(re.findall(r"\{(\w+)\}", de)) == set(re.findall(r"\{(\w+)\}", en)), key
    code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "src/shopify_adapter").glob("*.py"))
    for key in re.findall(r"""\bt\(\s*"(\w+)["]""", code):
        assert key in SENTENCES, key
