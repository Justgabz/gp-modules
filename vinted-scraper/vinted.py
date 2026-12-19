"""Scraper di annunci Vinted basato su ``vinted-scraper``.

La libreria esterna possiede la sessione HTTP; un client iniettato permette di
testare paginazione e parsing offline. La query è testo libero e l'identificatore
degli annunci è un valore scelto dal chiamante: nessun vincolo ISBN/EAN.

Nota: l'apertura sessione del client esterno può fallire con HTTP 403/406
(anti-bot) prima di qualsiasi ricerca; l'eccezione ``RuntimeError`` viene
propagata e gestita dal chiamante.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from vinted_scraper import VintedScraper as _VintedClient

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_DOMAIN",
    "DEFAULT_MAX_PAGES",
    "DEFAULT_REQUEST_DELAY_SECONDS",
    "Listing",
    "VintedBrowseScraper",
]

DEFAULT_DOMAIN = "https://www.vinted.it"
DEFAULT_MAX_PAGES = 10
DEFAULT_REQUEST_DELAY_SECONDS = 0.1


@dataclass(frozen=True)
class Listing:
    """Annuncio normalizzato minimo; il payload originale vive in ``raw``."""

    title: str
    url: str
    price: Decimal
    currency: str = "EUR"
    identifier: str | None = None
    shipping_cost: Decimal | None = None
    marketplace: str = "Vinted"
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


def _item_snapshot(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return dict(item)
    snapshot: dict[str, Any] = {}
    for name in ("id", "title", "price", "currency", "url"):
        if hasattr(item, name):
            snapshot[name] = getattr(item, name)
    return snapshot


class VintedBrowseScraper:
    marketplace_name = "Vinted"

    def __init__(
        self,
        domain: str = DEFAULT_DOMAIN,
        max_pages: int = DEFAULT_MAX_PAGES,
        request_delay: float = DEFAULT_REQUEST_DELAY_SECONDS,
        per_page: int | None = None,
        *,
        client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_pages < 1:
            raise ValueError("max_pages deve essere almeno 1")
        if request_delay < 0:
            raise ValueError("request_delay non può essere negativo")
        if per_page is not None and per_page < 1:
            raise ValueError("per_page deve essere almeno 1")

        self.domain = domain.rstrip("/")
        self.max_pages = max_pages
        self.request_delay = request_delay
        self.per_page = per_page
        self.client = client if client is not None else _VintedClient(domain)
        self._sleep = sleep

    def search(
        self,
        query: str,
        max_price: Decimal | float | None = None,
        on_page: Callable[[int, int], None] | None = None,
        *,
        identifier: str | None = None,
    ) -> list[Listing]:
        """Cerca su tutte le pagine disponibili, senza duplicare gli annunci."""
        listings: list[Listing] = []
        seen_urls: set[str] = set()
        seen_pages: set[tuple[Any, ...]] = set()
        requested_page = False
        target = identifier if identifier is not None else query

        for page in range(1, self.max_pages + 1):
            if requested_page and self.request_delay:
                self._sleep(self.request_delay)
            requested_page = True

            try:
                params: dict[str, Any] = {"search_text": query, "page": page}
                if self.per_page is not None:
                    params["per_page"] = self.per_page
                items = self.client.search(params) or []
            except RuntimeError as exc:
                error_message = str(exc)
                if "error code: 400" in error_message or "HTTP 400" in error_message:
                    logger.debug(
                        "Limite pagine Vinted raggiunto per %s alla pagina %s",
                        query,
                        page,
                    )
                else:
                    logger.warning(
                        "Errore durante l'estrazione da Vinted per %s (pagina %s): %s",
                        query,
                        page,
                        exc,
                    )
                break
            except Exception as exc:  # il client esterno può sollevare errori vari
                logger.warning(
                    "Errore durante l'estrazione da Vinted per %s (pagina %s): %s",
                    query,
                    page,
                    exc,
                )
                break

            if on_page is not None:
                on_page(page, len(items))

            if not items:
                break

            fingerprint = tuple(self._item_identity(item) for item in items)
            if fingerprint in seen_pages:
                logger.debug(
                    "Pagina ripetuta per %s alla pagina %s; termino la paginazione",
                    query,
                    page,
                )
                break
            seen_pages.add(fingerprint)

            for item in items:
                listing = self._to_listing(item, target, max_price)
                if listing is None:
                    continue
                if listing.url in seen_urls:
                    continue
                seen_urls.add(listing.url)
                listings.append(listing)

        return listings

    def find(self, target: str, limit: int = 200) -> list[Listing]:
        """Scorciatoia: ricerca il testo ``target`` e lo usa come identificatore."""
        return self.search(target, identifier=target)

    @staticmethod
    def _item_identity(item: Any) -> Any:
        identifier = getattr(item, "id", None)
        if identifier is not None:
            return identifier
        url = getattr(item, "url", None)
        if url:
            return url
        return f"{getattr(item, 'title', None)}|{getattr(item, 'price', None)}"

    def _to_listing(
        self,
        item: Any,
        target: str,
        max_price: Decimal | float | None = None,
    ) -> Listing | None:
        try:
            price = Decimal(str(item.price))
        except (InvalidOperation, TypeError, AttributeError):
            return None

        if max_price is not None and price > Decimal(str(max_price)):
            return None

        title = str(getattr(item, "title", None) or "").strip()
        if not title:
            return None

        raw_url = str(getattr(item, "url", None) or "")
        if raw_url.startswith("/"):
            absolute_url = f"{self.domain}{raw_url}"
        elif not raw_url.startswith("http"):
            absolute_url = f"{self.domain}/{raw_url}"
        else:
            absolute_url = raw_url

        try:
            return Listing(
                title=title,
                url=absolute_url,
                price=price,
                currency=getattr(item, "currency", None) or "EUR",
                identifier=target,
                shipping_cost=None,
                marketplace=self.marketplace_name,
                raw=_item_snapshot(item),
            )
        except ValueError as exc:
            logger.debug("Annuncio Vinted scartato per %s: %s", target, exc)
            return None
