import pytest
from conftest import ago, eur, line, order

from shopify_adapter.service import UserError

FROM = ago(10)[:10]


async def test_revenue_after_all_discounts(service):
    r = await service.reports.sales(FROM)
    rows = {x["article"]: x for x in r["rows"]}
    # cheese: 20.00 − 3.33 in 1001 and 50.00 in the unpaid 1003; the test order never counts
    assert rows["Bergkäse – 250 g"]["gross"] == 66.67 and rows["Bergkäse – 250 g"]["quantity"] == 7
    assert rows["Bergkäse – 250 g"]["net"] == 62.31
    assert r["totals"]["orders"] == 3 and r["totals"]["goods_gross"] == 164.9


async def test_returned_articles_do_not_count(service, store):
    store.scopes.append("read_all_orders")
    r = await service.reports.sales(ago(50)[:10], ago(30)[:10])
    assert r["rows"][0]["quantity"] == 1 and r["rows"][0]["returned"] == 1 and r["rows"][0]["gross"] == 10.0
    assert r["totals"]["refunded"] == 10.0


async def test_groups(service):
    await (await service.orders.bundles.plan_set("PAK-1", [{"sku": "HON-1", "quantity": 3}])).run()
    parts = (await service.reports.sales(FROM, group="part"))["rows"]
    assert {"article": "Honig", "unit": "", "quantity": 7.0} in parts
    days = (await service.reports.sales(FROM, group="day"))["rows"]
    assert [d["orders"] for d in days] == [1, 2]
    with pytest.raises(UserError):
        await service.reports.sales(FROM, group="stunde")


async def test_prices_without_tax(service, store):
    # as in shops that add the tax on top: 10.00 + 1.90
    o = order(2001, 1, [line(1, "BRE-1", 1, "10.00", rate=19, taxed="1.90")], "11.90", "1.90", taxesIncluded=False)
    o["shippingLines"] = []
    store.orders = [o]
    r = await service.reports.accounting(FROM)
    assert r["totals"]["by_rate"] == {"19%": {"net": 10.0, "tax": 1.9}} and "other" not in r["sales"][0]


async def test_accounting_splits_rates_and_counts_refunds_on_their_day(service):
    r = await service.reports.accounting(FROM)
    assert [s["order"] for s in r["sales"]] == ["#1001", "#1002", "#1003"]
    assert all("other" not in s for s in r["sales"])  # articles and shipping explain every total
    assert r["sales"][1]["by_rate"] == {"7%": {"net": 77.48, "tax": 5.42}, "19%": {"net": 10.0, "tax": 1.9}}
    assert r["refunds"] == [{"order": "#990", "date": r["refunds"][0]["date"], "gross": 10.0, "tax_on_items": 0.65}]
    assert r["totals"]["gross"] == 179.6 and r["totals"]["remaining"] == 169.6
    assert r["totals"]["payment_fees"] == {"shopify_payments": 0.85}


async def test_an_unexplained_rest_is_shown(service, store):
    store.orders[0]["totalPriceSet"] = eur("32.90")
    r = await service.reports.accounting(FROM)
    assert r["sales"][0]["other"] == 3.0 and any("other" in n for n in r["notices"])


async def test_reconcile(service):
    bookings = [
        {"reference": "Rechnung zu Bestellung #1001", "amount": 29.90},
        {"reference": "Shop 1002", "amount": 90},
        {"reference": "Bestellung 10011", "amount": 5},
    ]
    r = await service.reports.reconcile(FROM, "", bookings)
    assert r["matching"] == 1
    assert [x["order"] for x in r["not_booked"]] == ["#1003", "#990"]
    assert r["different"][0]["order"] == "#1002" and r["different"][0]["booked"] == 90.0
    assert r["not_in_store"] == [{"reference": "Bestellung 10011", "amount": 5.0}]
    done = await service.reports.reconcile(FROM, "", bookings + [{"reference": "Gutschrift 990", "amount": -10}])
    assert done["matching"] == 2 and [x["order"] for x in done["not_booked"]] == ["#1003"]
    both = await service.reports.reconcile(FROM, "", [{"reference": "1001 und 1002", "amount": 124.7}])
    assert len(both["several_orders_in_one_booking"]) == 1 and [x["order"] for x in both["not_booked"]] == [
        "#1003",
        "#990",
    ]


async def test_history_gap_is_said(service, store):
    long_ago = ago(100)[:10]
    assert any("60 Tage" in n for n in (await service.reports.sales(long_ago))["notices"])
    store.scopes.append("read_all_orders")
    service._cache.clear()
    assert not any("60 Tage" in n for n in (await service.reports.sales(long_ago))["notices"])


async def test_bad_periods(service):
    for start, end in (("gestern", ""), (ago(1)[:10], ago(5)[:10]), ("2020-01-01", "2026-01-01")):
        with pytest.raises(UserError):
            await service.reports.sales(start, end)


async def test_the_day_is_the_stores_day(service, store):
    o = order(2002, 0, [line(1, "HON-1", 1, "10.00", taxed="0.65")], "14.90", "0.97")
    o["processedAt"] = o["updatedAt"] = "2026-06-30T22:30:00Z"  # half past midnight on 1 July in Berlin
    store.orders = [o]
    r = await service.reports.sales("2026-07-01", "2026-07-01", "day")
    assert [d["day"] for d in r["rows"]] == ["2026-07-01"]
