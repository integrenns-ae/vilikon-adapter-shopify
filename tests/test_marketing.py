from datetime import date, timedelta

import pytest

from shopify_adapter.service import UserError

END = str(date.today() + timedelta(days=14))


async def test_product_texts_change_only_what_is_named_and_keep_the_old_version(service, store):
    m = service.marketing
    plan = await m.plan_product("1102", {"description_html": "<p>Neu &amp; gut</p>", "seo_title": "Honig kaufen"})
    assert "Alt" in plan.preview and "Neu" in plan.preview
    await plan.run()
    body = store.changes[0][1]["product"]
    del body["deleteConflictingConstrainedMetafields"]  # the schema fills in its default
    assert body == {
        "id": "gid://shopify/Product/1102",
        "descriptionHtml": "<p>Neu &amp; gut</p>",
        "seo": {"title": "Honig kaufen", "description": "Alt"},
    }
    before = (await m.product("1102"))["before_last_change"]
    assert before["description_html"] == "<p>Alt</p>" and before["seo_title"] == "" and "title" not in before


@pytest.mark.parametrize(
    "text",
    [
        "<script>x</script>",
        '<img src="x" onerror="y">',
        '<a href="javascript:x">y</a>',
        '<a href="&#106;avascript:x">y</a>',
        "<iframe src=x></iframe>",
        "<svg/onload=x>",
        "<x-y>z</x-y>",
    ],
)
async def test_nothing_active_gets_into_a_product_page(service, text):
    with pytest.raises(UserError):
        await service.marketing.plan_product("1102", {"description_html": text})


async def test_product_refusals(service):
    for product, values in (
        ("1102", {"title": "Honig"}),
        ("1102", {"title": " "}),
        ("999999", {"title": "x"}),
        ("x/y", {}),
    ):
        with pytest.raises(UserError):
            await service.marketing.plan_product(product, values)


async def test_discount(service, store):
    v = {"code": "honig10", "percent": 10, "end": END, "products": ["1102"], "minimum_order": 30, "usage_limit": 50}
    plan = await service.marketing.plan_discount(v)
    assert "HONIG10" in plan.preview and "10 %" in plan.preview and "30,00 €" in plan.preview
    await plan.run()
    d = store.changes[0][1]["basicCodeDiscount"]
    assert d["customerGets"]["value"] == {"percentage": 0.1} and d["usageLimit"] == 50
    assert d["customerGets"]["items"] == {"products": {"productsToAdd": ["gid://shopify/Product/1102"]}}
    assert d["context"] == {"all": "ALL"} and d["appliesOncePerCustomer"] is True


async def test_discount_refusals(service):
    good = {"code": "HONIG10", "percent": 10, "end": END}
    for change in (
        {"percent": 101},
        {"percent": 0},
        {"amount": 5},
        {"end": ""},
        {"end": "2020-01-01"},
        {"code": "ä"},
        {"products": ["42424242"]},
        {"usage_limit": 0.5},
        {"minimum_order": -1},
    ):
        with pytest.raises(UserError):
            await service.marketing.plan_discount(good | change)


async def test_ending_a_discount(service, store):
    found = (await service.marketing.discounts())["discounts"]
    assert found[0]["codes"] == ["HERBST10"] and found[0]["used"] == 4
    await (await service.marketing.plan_end_discount("701")).run()
    assert store.changes == [("end", {"id": "gid://shopify/DiscountCodeNode/701"})]
    for wrong in ("702", "703", "x"):  # an automatic discount, none, nonsense
        with pytest.raises(UserError):
            await service.marketing.plan_end_discount(wrong)


async def test_campaigns_are_drafts_in_this_tool(service, store):
    m = service.marketing
    new = m.save_campaign({"text": "Liebe Kunden", "subject": "Herbst"})
    m.save_campaign({"id": new["id"], "text": "Neue Fassung"})
    assert [c["text"] for c in m.list_campaigns()["campaigns"]] == ["Neue Fassung"]
    with pytest.raises(UserError):
        m.save_campaign({"id": "k-fremd", "text": "x"})
    assert store.seen == []
