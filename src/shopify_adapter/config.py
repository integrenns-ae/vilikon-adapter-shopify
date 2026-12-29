"""Settings, read from the environment only. Nothing here is ever written to a file or a log."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

API_VERSION = "2026-10"
WRITE_MODES = ("off", "confirm", "on")
_SHOP = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


def _on(value: str | None, default: bool = False) -> bool:
    text = (value or "").strip().lower()
    return default if not text else text in ("1", "on", "yes", "true", "ja")


def _int(value: str | None) -> int:
    try:
        return max(0, int((value or "").strip() or 0))
    except ValueError:
        return 0


def shop_handle(value: str | None) -> str:
    """The store's own name in front of .myshopify.com, from whatever the owner pasted. "" if it is something else:
    the secret only ever goes to a myshopify.com address."""
    text = (value or "").strip().lower()
    text = re.sub(r"^https?://", "", text)
    text = re.sub(r"^admin\.shopify\.com/store/", "", text).split("/")[0]
    text = text.removesuffix(".myshopify.com")
    return text if _SHOP.fullmatch(text) else ""


@dataclass(frozen=True)
class Settings:
    shop: str = ""
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    access_token: str = field(default="", repr=False)
    writes: str = "confirm"
    lang: str = "de"
    paid_only: bool = True
    location: str = ""
    low_stock: int = 0
    overdue_days: int = 0
    bundle_words: tuple[str, ...] = ()
    data_dir: Path = Path(".")
    token: str = field(default="", repr=False)
    host: str = "127.0.0.1"
    port: int = 8080
    base_path: str = ""
    ki: bool = False

    @property
    def base_url(self) -> str:
        return f"https://{self.shop}.myshopify.com"

    @property
    def in_vilikon(self) -> bool:
        """Vilikon's tool runtime gives every tool a BASE_PATH below /werkzeug/."""
        return self.base_path.startswith("/werkzeug/")

    @property
    def configured(self) -> bool:
        return bool(self.shop and (self.access_token or (self.client_id and self.client_secret)))

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        writes = (e.get("SHOPIFY_WRITES") or "confirm").strip().lower()
        base_path = (e.get("BASE_PATH") or "").strip()
        lang = (e.get("SHOPIFY_LANG") or e.get("VILIKON_LANGUAGE") or "de").strip().lower()
        words = e.get("SHOPIFY_BUNDLE_WORDS", "Paket, Box, Set, Bundle")
        return cls(
            shop=shop_handle(e.get("SHOPIFY_SHOP")),
            client_id=(e.get("SHOPIFY_CLIENT_ID") or "").strip(),
            client_secret=(e.get("SHOPIFY_CLIENT_SECRET") or "").strip(),
            access_token=(e.get("SHOPIFY_ACCESS_TOKEN") or "").strip(),
            writes=writes if writes in WRITE_MODES else "confirm",
            lang="en" if lang.startswith("en") else "de",
            paid_only=_on(e.get("SHOPIFY_PAID_ONLY"), True),
            location=(e.get("SHOPIFY_LOCATION") or "").strip(),
            low_stock=_int(e.get("SHOPIFY_LOW_STOCK")),
            overdue_days=_int(e.get("SHOPIFY_OVERDUE_DAYS")),
            bundle_words=tuple(w.strip().lower() for w in words.split(",") if w.strip()),
            data_dir=Path(e.get("DATA_DIR") or "."),
            token=(e.get("ADAPTER_TOKEN") or "").strip(),
            host=(e.get("HOST") or "127.0.0.1").strip(),
            port=int(e.get("PORT") or 8080),
            base_path=base_path,
            ki=_on(e.get("SHOPIFY_KI")) or base_path.startswith("/werkzeug/"),
        )
