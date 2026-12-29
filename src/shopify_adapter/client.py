"""A thin client for one store's GraphQL Admin API.

It knows how to sign in (client credentials of the merchant's own app, a token for 24 hours), Shopify's cost based
rate limit, paging and how Shopify reports errors; it knows nothing about what a request means.
Docs: https://shopify.dev/docs/api/admin-graphql
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import API_VERSION, Settings

RETRIES = (1.0, 3.0)  # waits before the 2nd and 3rd attempt on 5xx or a dropped connection
THROTTLE_TRIES = 6
RENEW_BEFORE = 300.0  # seconds before a token runs out


@dataclass
class ApiError(Exception):
    """An answer from Shopify that is not a success. `code` is Shopify's own code, e.g. ACCESS_DENIED."""

    code: str
    messages: list[str] = field(default_factory=list)
    status: int = 200

    def __str__(self) -> str:
        return f"Shopify {self.status} {self.code}: {'; '.join(self.messages)[:300]}"


class Unreachable(Exception):
    pass


class NotConfigured(Exception):
    pass


class ShopifyClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(40.0, connect=10.0),
            transport=transport,
            follow_redirects=False,  # the secret and the token never follow a redirect elsewhere
            headers={"User-Agent": "vilikon-adapter-shopify"},
        )
        self._token = ""
        self._token_until = 0.0
        self._lock = asyncio.Lock()
        self.served_version = ""  # what Shopify answered with; differs once API_VERSION is out of support

    async def aclose(self) -> None:
        await self._http.aclose()

    # ---------- signing in ----------

    async def _access_token(self) -> str:
        s = self.settings
        if not s.configured:
            raise NotConfigured
        if s.access_token:
            return s.access_token
        async with self._lock:
            if self._token and time.monotonic() < self._token_until - RENEW_BEFORE:
                return self._token
            r = await self._post(
                f"{s.base_url}/admin/oauth/access_token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": s.client_id,
                    "client_secret": s.client_secret,
                },
                retry=True,
            )
            body = _json(r)
            if r.status_code != 200 or not body.get("access_token"):
                text = f"{body.get('error', '')} {body.get('error_description', '')} {r.text[:2000]}"
                code = "SHOP_NOT_PERMITTED" if "shop_not_permitted" in text else "SIGN_IN_FAILED"
                raise ApiError(code, [str(body.get("error") or "")], r.status_code)
            self._token = str(body["access_token"])
            self._token_until = time.monotonic() + float(body.get("expires_in") or 3600)
            return self._token

    async def _post(self, url: str, *, retry: bool, **kw: Any) -> httpx.Response:
        """`retry=False` (a change that Shopify cannot recognise as a repeat) is only tried again when the request
        never reached Shopify."""
        for attempt in range(len(RETRIES) + 1):
            last = attempt == len(RETRIES)
            try:
                r = await self._http.post(url, **kw)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                if last:
                    raise Unreachable(type(e).__name__) from e
            except httpx.TransportError as e:
                if last or not retry:
                    raise Unreachable(type(e).__name__) from e
            else:
                if r.status_code < 500 or last or not retry:
                    return r
            await asyncio.sleep(RETRIES[attempt])
        raise AssertionError

    # ---------- GraphQL ----------

    async def run(self, document: str, variables: dict | None = None, *, retry: bool | None = None) -> dict:
        """One operation. Any error in the answer raises; half an answer is never passed on as a whole one."""
        if retry is None:
            retry = not document.lstrip().startswith("mutation")
        renewed = False
        for attempt in range(THROTTLE_TRIES):
            token = await self._access_token()
            r = await self._post(
                f"{self.settings.base_url}/admin/api/{API_VERSION}/graphql.json",
                json={"query": document, "variables": variables or {}},
                headers={"X-Shopify-Access-Token": token},
                retry=retry,
            )
            if r.status_code == 401 and not renewed and not self.settings.access_token:
                renewed, self._token = True, ""
                continue
            if r.status_code == 429 and attempt < THROTTLE_TRIES - 1:
                await asyncio.sleep(2.0)
                continue
            if r.status_code != 200:
                raise ApiError("HTTP", [], r.status_code)
            self.served_version = r.headers.get("X-Shopify-API-Version", "")
            body = _json(r)
            errors = body.get("errors")
            if not errors:
                return body.get("data") or {}
            if isinstance(errors, str):
                raise ApiError("HTTP", [errors], r.status_code)
            codes = [str((e.get("extensions") or {}).get("code") or "") for e in errors]
            if "THROTTLED" in codes and attempt < THROTTLE_TRIES - 1:
                await asyncio.sleep(_wait(body))
                continue
            code = next((c for c in codes if c), "GRAPHQL")
            raise ApiError(code, [str(e.get("message") or "") for e in errors])
        raise ApiError("THROTTLED")

    async def change(self, document: str, variables: dict, *, retry: bool = False) -> dict:
        """One mutation; the first field of its answer. Shopify's `userErrors` raise like any other error."""
        data = await self.run(document, variables, retry=retry)
        result = next(iter(data.values()), None) or {}
        problems = result.get("userErrors") or []
        if problems:
            code = next((str(p["code"]) for p in problems if p.get("code")), "USER_ERROR")
            raise ApiError(code, [str(p.get("message") or "") for p in problems])
        return result

    async def pages(self, document: str, variables: dict | None = None, *, size: int = 50) -> AsyncIterator[dict]:
        """Every node of the operation's single connection. A page that is too expensive for Shopify is halved."""
        cursor = None
        while True:
            try:
                data = await self.run(document, {**(variables or {}), "first": size, "after": cursor})
            except ApiError as e:
                if e.code == "MAX_COST_EXCEEDED" and size > 1:
                    size = max(1, size // 2)
                    continue
                raise
            page = _connection(data)
            for node in page.get("nodes") or []:
                yield node
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return
            cursor = info.get("endCursor")


def _connection(data: Any) -> dict:
    """The outermost connection of an answer, however deep it sits (order { lineItems { nodes } })."""
    while isinstance(data, dict) and "nodes" not in data:
        data = next((v for v in data.values() if isinstance(v, dict)), None)
    return data or {}


def _json(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _wait(body: dict) -> float:
    cost = (body.get("extensions") or {}).get("cost") or {}
    state = cost.get("throttleStatus") or {}
    try:
        missing = float(cost["requestedQueryCost"]) - float(state["currentlyAvailable"])
        return min(max(missing / float(state["restoreRate"]), 0.5), 20.0)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return 2.0
