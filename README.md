# vilikon-adapter-shopify

An MCP server and [Vilikon](https://vilikon.com) tool for **one merchant's own Shopify store**. It talks to Shopify's GraphQL Admin API with the merchant's own app and credentials; nobody else sits in between.

This repository is a template. For use in a business, make a copy that belongs to that business.

## What it does

| Area | Functions |
|---|---|
| Orders and picking list | open orders, one order, everything to pack now per article and per order, bundles broken into their parts |
| Shipping | mark an order or a part of it as shipped, tracking numbers |
| Stock | stock per location, set after a count, add and remove |
| Reports and bookkeeping | revenue by product, part, day, week or month; tax per rate, refunds, fees; comparison with the bookkeeping |
| Marketing | product texts, discount codes, drafts for campaigns |

Reading answers right away. Every change to the store is shown first and only carried out after a second step: in Vilikon the owner's approval card, over MCP a confirmation code. It prints no labels and sends no messages to customers; only if `notify_customer` is set does Shopify send its own shipping e-mail.

## Access to the store

Since January 2026 new apps are made in Shopify's Dev Dashboard. App and store have to belong to the same Shopify organization, so the merchant does this with their own account:

1. Open the [Dev Dashboard](https://dev.shopify.com/dashboard/) and create an app.
2. Create a version with these access scopes and release it:

   ```
   read_orders,read_merchant_managed_fulfillment_orders,write_merchant_managed_fulfillment_orders,read_products,write_products,read_inventory,write_inventory,read_locations,read_discounts,write_discounts
   ```

   For reading only, leave out the `write_` scopes. Add `read_all_orders` for reports that go back further than 60 days.
3. In the app's settings, under access requests, switch on **protected customer data**, and there name and address if shipping addresses are wanted. Shopify grants this to an app for the merchant's own store without a review.
4. Install the app in the store.
5. Copy the client ID and the client secret from the app's settings.

`check_connection` (in Vilikon the connection test) says what is still missing.

## Running it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt .
.venv/bin/python -m shopify_adapter stdio   # for a local MCP client
.venv/bin/python -m shopify_adapter serve   # HTTP: MCP under /mcp, Vilikon under /ki/
```

| Variable | Meaning |
|---|---|
| `SHOPIFY_SHOP` | the name in front of `.myshopify.com` |
| `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` | from the app's settings |
| `SHOPIFY_ACCESS_TOKEN` | instead of these two: the fixed token of an app made in the Shopify admin before 2026 |
| `SHOPIFY_WRITES` | `confirm` (default), `on` or `off`, for MCP |
| `SHOPIFY_PAID_ONLY` | `true` (default): only paid orders are on the picking list |
| `SHOPIFY_LOCATION` | the location to pack from and to count stock in, if there are several |
| `SHOPIFY_LOW_STOCK`, `SHOPIFY_OVERDUE_DAYS` | limits for Vilikon's events, `0` = off |
| `SHOPIFY_BUNDLE_WORDS` | words that mark an article as a bundle |
| `SHOPIFY_LANG` | `de` (default) or `en`; in Vilikon the language of the instance |
| `ADAPTER_TOKEN` | bearer token for `/mcp`; required on any address but the loopback one |
| `DATA_DIR` | bundle contents, campaign drafts, replaced product texts, approvals already carried out |

## Good to know

- **Bundles.** Bundles made with Shopify's own function arrive already split. For anything else the contents are recorded once with `set_bundle`.
- **Revenue** counts on the day of the order, after every discount; refunds in the bookkeeping report count on the day they were paid back. `other` shows what articles and shipping do not explain.
- **Personal data.** The picking list has no names or addresses. An order's address is only read when asked for, and never stored.
- **API version.** `config.py` pins Shopify's API version. Shopify supports each for at least a year; `check_connection` says when it has run out.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest && .venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python tools/schema.py            # every query against Shopify's live schema
.venv/bin/python tools/schema.py --write    # refresh the schema the tests run on
.venv/bin/python tools/manifest.py          # write both MODULE.json files
```

The tests run every query against the used part of Shopify's real schema, with invented data. They do not replace a try in a development store.

Not affiliated with Shopify. MIT license.
