"""Scraper di annunci eBay tramite Browse API.

Generico: la ricerca è testo libero, categoria e filtri sono parametri del
chiamante e l'identificatore associato agli annunci è un valore libero scelto
dal chiamante. La sessione HTTP è iniettabile per test offline/replay.
"""

from __future__ import annotations

import base64
import logging
import os
import random
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from curl_cffi.requests import Session

logger = logging.getLogger(__name__)

__all__ = ["EbayBrowseScraper", "EbayConfigurationError", "EbayError", "Listing"]


@dataclass(frozen=True)
class Listing:
    """Annuncio normalizzato minimo; il payload originale vive in ``raw``."""

    title: str
    url: str
    price: Decimal
    currency: str = "EUR"
    identifier: str | None = None
    shipping_cost: Decimal | None = None
    marketplace: str = "eBay"
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        if not str(self.title).strip():
            raise ValueError("title non può essere vuoto")
        if not str(self.url).startswith(("http://", "https://")):
            raise ValueError("url deve essere assoluto")
        if not isinstance(self.price, Decimal) or self.price < 0:
            raise ValueError("price deve essere un Decimal non negativo")
        if len(str(self.currency)) != 3:
            raise ValueError("currency deve avere 3 lettere")


class EbayError(RuntimeError):
    """Errore generico eBay."""


class EbayConfigurationError(EbayError):
    """Credenziali o ambiente eBay non configurati."""


_USER_AGENTS = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
)


class EbayBrowseScraper:
    api_hosts = {
        "production": "https://api.ebay.com",
        "sandbox": "https://api.sandbox.ebay.com",
    }
    marketplace_name = "eBay"
    user_agents = _USER_AGENTS

    def __init__(
        self,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        marketplace_id: str = "EBAY_IT",
        environment: str | None = None,
        session: Session | None = None,
        delay_range: tuple[float, float] = (0.1, 0.1),
        sleep: Any = None,
        rng: Any = None,
        progress_callback: Callable[[str], None] | None = None,
    ) -> None:
        if delay_range[0] < 0 or delay_range[1] < delay_range[0]:
            raise ValueError("delay_range non valido")
        self.session = session or Session(impersonate="chrome")
        self.delay_range = delay_range
        self._sleep = sleep if sleep is not None else time.sleep
        self._rng = rng if rng is not None else random
        self._has_requested = False
        self.progress_callback = progress_callback
        self.client_id = client_id or os.getenv("EBAY_CLIENT_ID")
        self.client_secret = client_secret or os.getenv("EBAY_CLIENT_SECRET")
        self.marketplace_id = marketplace_id
        self.environment = (
            environment or os.getenv("EBAY_ENVIRONMENT", "production")
        ).lower()
        try:
            api_host = self.api_hosts[self.environment]
        except KeyError as exc:
            raise EbayConfigurationError(
                "EBAY_ENVIRONMENT deve essere 'sandbox' oppure 'production'."
            ) from exc
        self.token_url = f"{api_host}/identity/v1/oauth2/token"
        self.search_url = f"{api_host}/buy/browse/v1/item_summary/search"
        self.item_url = f"{api_host}/buy/browse/v1/item"
        self._access_token: str | None = None

    def report(self, message: str) -> None:
        if self.progress_callback is not None:
            self.progress_callback(message)

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        if self._has_requested:
            self._sleep(self._rng.uniform(*self.delay_range))
        self._has_requested = True
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("User-Agent", self._rng.choice(self.user_agents))
        return self.session.request(method, url, headers=headers, timeout=20, **kwargs)

    def search(
        self,
        query: str,
        limit: int = 50,
        *,
        identifier: str | None = None,
        max_price: float | None = None,
        min_price: float = 0,
        category_ids: str | None = None,
        currency: str | None = "EUR",
        condition: str | None = (
            "USED_EXCELLENT|USED_VERY_GOOD|USED_GOOD|USED_ACCEPTABLE"
        ),
        buying_options: tuple[str, ...] = ("FIXED_PRICE",),
        sort: str | None = "bestMatch",
    ) -> list[Listing]:
        """Cerca ``query`` su eBay Browse API e restituisce annunci normalizzati.

        ``identifier`` è un valore libero del chiamante copiato in ogni
        ``Listing.identifier`` (default: ``query``). Con ``category_ids=None`` la
        ricerca non è ristretta a una categoria.
        """
        if not self.client_id or not self.client_secret:
            raise EbayConfigurationError(
                "Imposta EBAY_CLIENT_ID e EBAY_CLIENT_SECRET per usare eBay Browse API."
            )
        if not str(query).strip():
            raise ValueError("query non può essere vuota")
        if min_price < 0 or (max_price is not None and max_price < min_price):
            raise ValueError("I prezzi devono rispettare 0 <= min_price <= max_price")
        if self._access_token is None:
            self._access_token = self._get_access_token()

        filters = []
        if max_price is not None or min_price > 0:
            filters.append(
                f"price:[{min_price}..{max_price if max_price is not None else ''}]"
            )
        if buying_options:
            filters.append(f"buyingOptions:{{{'|'.join(buying_options)}}}")
        if currency:
            filters.append(f"priceCurrency:{currency}")
        if condition:
            filters.append(f"conditions:{{{condition}}}")

        target = max(limit, 1)
        page_size = min(target, 200)
        offset = 0
        page_number = 0
        seen_item_ids: set[str] = set()
        listings: list[Listing] = []
        listing_identifier = identifier if identifier is not None else query

        while len(listings) < target:
            page_number += 1
            self.report(f"eBay: richiesta pagina {page_number} (offset {offset}).")
            response = self.request(
                "GET",
                self.search_url,
                params={
                    **({"category_ids": category_ids} if category_ids else {}),
                    "limit": page_size,
                    "offset": offset,
                    "fieldgroups": "EXTENDED",
                    "filter": ",".join(filters),
                    "q": query,
                    **({"sort": sort} if sort else {}),
                },
                headers={
                    "Authorization": f"Bearer {self._access_token}",
                    "X-EBAY-C-MARKETPLACE-ID": self.marketplace_id,
                },
            )
            response.raise_for_status()
            data = response.json()
            item_summaries = data.get("itemSummaries", [])
            self.report(
                f"eBay: pagina {page_number} ricevuta, "
                f"{len(item_summaries)} annunci da controllare."
            )
            if not item_summaries:
                break

            for item in item_summaries:
                if len(listings) >= target:
                    break

                item_id = item.get("itemId")
                item_id_text = str(item_id) if item_id is not None else None
                if item_id_text is not None and item_id_text in seen_item_ids:
                    continue
                if item_id_text is not None:
                    seen_item_ids.add(item_id_text)

                price = _decimal_at(item.get("price", {}).get("value"))
                if price is None:
                    continue

                try:
                    listings.append(
                        Listing(
                            title=item["title"],
                            url=item["itemWebUrl"],
                            price=price,
                            currency=item.get("price", {}).get("currency") or "EUR",
                            identifier=listing_identifier,
                            shipping_cost=_shipping_cost(
                                item.get("shippingOptions", [])
                            ),
                            marketplace=self.marketplace_name,
                            raw=dict(item),
                        )
                    )
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue

            self.report(
                f"eBay: trovati {len(listings)} annunci su {target} richiesti."
            )
            if data.get("total") is not None:
                total = int(data["total"])
                if offset + len(item_summaries) >= total:
                    break
            elif len(item_summaries) < page_size:
                break
            offset += len(item_summaries)

        return listings[:target]

    def find(self, target: str, limit: int = 200) -> list[Listing]:
        """Scorciatoia: cerca ``target`` ordinando per prezzo e lo usa come identificatore."""
        return self.search(target, limit, identifier=target, sort="price")

    def _get_access_token(self) -> str:
        if not self.client_id or not self.client_secret:
            raise EbayConfigurationError(
                "Imposta EBAY_CLIENT_ID e EBAY_CLIENT_SECRET per usare eBay Browse API."
            )
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()
        response = self.request(
            "POST",
            self.token_url,
            data={
                "grant_type": "client_credentials",
                "scope": "https://api.ebay.com/oauth/api_scope",
            },
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        response.raise_for_status()
        return str(response.json()["access_token"])


def _decimal_at(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _shipping_cost(options: list[dict[str, Any]]) -> Decimal | None:
    costs = [
        price
        for option in options
        if (price := _decimal_at(option.get("shippingCost", {}).get("value")))
        is not None
    ]
    return min(costs) if costs else None
