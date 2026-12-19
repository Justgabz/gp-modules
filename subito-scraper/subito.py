"""Scraper di annunci Subito.it tramite l'API interna Hades.

Modulo generico: la ricerca è testuale, la blacklist delle parole escluse è un
parametro opzionale e la risoluzione ``codice -> titolo`` è una callback
iniettata dal chiamante. La sessione HTTP usa ``curl_cffi``.
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Optional

from curl_cffi import requests as cffi_requests

logger = logging.getLogger(__name__)

__all__ = [
    "Listing",
    "SubitoBrowseScraper",
    "SubitoListing",
    "SubitoScraper",
    "SubitoScraperConfig",
]

TitleResolver = Callable[[str], Optional[str]]


@dataclass(frozen=True)
class Listing:
    """Annuncio normalizzato minimo; il payload originale vive in ``raw``."""

    title: str
    url: str
    price: Decimal
    currency: str = "EUR"
    identifier: str | None = None
    shipping_cost: Decimal | None = None
    marketplace: str = "Subito"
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


@dataclass(frozen=True)
class SubitoListing:
    """Rappresentazione normalizzata di un annuncio Subito."""

    id: str
    title: str
    price: Optional[float]
    shippable: bool
    city: str
    date_display: str
    url: str
    matched_query: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SubitoScraperConfig:
    """Configurazione per rate-limiting, retry e pulizia query.

    ``blacklist_pattern`` è un'espressione regolare opzionale (case-insensitive)
    applicata ai titoli: gli annunci che la matchano vengono scartati.
    """

    impersonate: str = "chrome"
    timeout: float = 15.0
    max_retries: int = 3
    retry_backoff: float = 2.0
    min_delay: float = 0.6
    max_delay: float = 1.4
    max_query_words: int = 5
    min_query_words: int = 2
    default_sort: str = "priceasc"
    proxy: Optional[str] = None
    blacklist_pattern: Optional[str] = None


class SubitoScraper:
    """Scraper per Subito.it basato sull'API interna Hades.

    Usare come context manager per riutilizzare la sessione TLS tra più ricerche.
    """

    BASE_URL = "https://hades.subito.it/v1/search/items"
    DEFAULT_HEADERS = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://www.subito.it",
        "Referer": "https://www.subito.it/",
        "X-Subito-Channel": "web",
    }

    def __init__(
        self,
        config: Optional[SubitoScraperConfig] = None,
        title_resolver: Optional[TitleResolver] = None,
    ) -> None:
        self.config = config or SubitoScraperConfig()
        self.title_resolver = title_resolver
        self._blacklist_re = (
            re.compile(self.config.blacklist_pattern, re.IGNORECASE)
            if self.config.blacklist_pattern
            else None
        )
        self._session: Optional[cffi_requests.Session] = None
        self._last_request_ts: float = 0.0

    def __enter__(self) -> "SubitoScraper":
        self._ensure_session()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _ensure_session(self) -> cffi_requests.Session:
        if self._session is None:
            proxies = (
                {"http": self.config.proxy, "https": self.config.proxy}
                if self.config.proxy
                else None
            )
            self._session = cffi_requests.Session(
                impersonate=self.config.impersonate,
                proxies=proxies,
            )
        return self._session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def build_candidate_queries(self, title: str) -> list[str]:
        """Genera query dalla più specifica alla più corta."""
        cleaned = re.sub(r"\(.*?\)|\[.*?\]", " ", title)
        main_part = re.split(r"\s*[:|]\s*|\s+[-–—/]\s+|\.", cleaned, maxsplit=1)[0]

        def _tokenize(text: str) -> list[str]:
            no_punct = re.sub(r"[^\w\sàèéìòùÀÈÉÌÒÙ]", " ", text)
            return [word for word in no_punct.split() if len(word) > 1]

        words = _tokenize(main_part) or _tokenize(cleaned)
        if not words:
            return []

        upper = min(len(words), self.config.max_query_words)
        lower = min(self.config.min_query_words, len(words))

        candidates: list[str] = []
        for count in range(upper, lower - 1, -1):
            query = " ".join(words[:count])
            if query and query not in candidates:
                candidates.append(query)
        return candidates

    def _is_valid_listing(self, title: str) -> bool:
        return self._blacklist_re is None or not self._blacklist_re.search(title)

    def _throttle(self) -> None:
        """Applica jitter tra richieste consecutive per evitare rate-limit."""
        elapsed = time.monotonic() - self._last_request_ts
        target_delay = random.uniform(self.config.min_delay, self.config.max_delay)
        if elapsed < target_delay:
            time.sleep(target_delay - elapsed)
        self._last_request_ts = time.monotonic()

    def _fetch_page(
        self,
        query: str,
        limit: int = 30,
        start: int = 0,
        category: Optional[str] = None,
        sort: Optional[str] = None,
    ) -> dict:
        session = self._ensure_session()
        params = {
            "q": query,
            "t": "s",
            "lim": limit,
            "start": start,
            "sort": sort or self.config.default_sort,
        }
        if category:
            params["c"] = category

        for attempt in range(1, self.config.max_retries + 1):
            self._throttle()
            try:
                response = session.get(
                    self.BASE_URL,
                    params=params,
                    headers=self.DEFAULT_HEADERS,
                    timeout=self.config.timeout,
                )
                if response.status_code in (429, 500, 502, 503, 504):
                    wait = self.config.retry_backoff**attempt + random.uniform(0.2, 0.8)
                    logger.warning(
                        "Subito HTTP %s su query %r (tentativo %d/%d). Attesa %.1fs.",
                        response.status_code,
                        query,
                        attempt,
                        self.config.max_retries,
                        wait,
                    )
                    time.sleep(wait)
                    continue

                response.raise_for_status()
                return response.json()
            except cffi_requests.RequestsError as exc:
                if attempt == self.config.max_retries:
                    raise
                wait = self.config.retry_backoff**attempt
                logger.warning(
                    "Errore rete Subito (%s), retry %d/%d tra %.1fs.",
                    exc,
                    attempt,
                    self.config.max_retries,
                    wait,
                )
                time.sleep(wait)

        raise RuntimeError(
            f"Falliti tutti i {self.config.max_retries} tentativi su Subito per query {query!r}."
        )

    def _parse_ads(
        self,
        payload: dict,
        matched_query: str,
        shippable_only: bool = False,
    ) -> list[SubitoListing]:
        listings: list[SubitoListing] = []

        for ad in payload.get("ads", []):
            title = ad.get("subject", "").strip()
            if not title or not self._is_valid_listing(title):
                continue

            price: Optional[float] = None
            shippable = False

            for feature in ad.get("features", []):
                uri = feature.get("uri")
                values = feature.get("values", [])
                if not values:
                    continue

                if uri == "/price":
                    try:
                        price = float(values[0].get("key"))
                    except (TypeError, ValueError):
                        price = None
                elif uri == "/item_shippable":
                    shippable = values[0].get("key") == "1"

            if shippable_only and not shippable:
                continue

            listings.append(
                SubitoListing(
                    id=ad.get("urn", ""),
                    title=title,
                    price=price,
                    shippable=shippable,
                    city=ad.get("geo", {}).get("town", {}).get("value", "N/D"),
                    date_display=ad.get("dates", {}).get("display", ""),
                    url=ad.get("urls", {}).get("default", ""),
                    matched_query=matched_query,
                )
            )

        return listings

    def search_by_query(
        self,
        title_or_query: str,
        *,
        limit: int = 30,
        start: int = 0,
        category: Optional[str] = None,
        shippable_only: bool = False,
        use_fallback: bool = True,
    ) -> list[SubitoListing]:
        """Cerca annunci; con fallback accorcia la query finché trova risultati."""
        queries = (
            self.build_candidate_queries(title_or_query)
            if use_fallback
            else [title_or_query.strip()]
        )

        for index, query in enumerate(queries, start=1):
            logger.debug("Subito tentativo %d/%d -> %r", index, len(queries), query)
            payload = self._fetch_page(
                query=query,
                limit=limit,
                start=start,
                category=category,
            )
            listings = self._parse_ads(
                payload, matched_query=query, shippable_only=shippable_only
            )
            if listings:
                return listings

        return []

    def search_by_code(
        self,
        code: str,
        *,
        limit: int = 30,
        category: Optional[str] = None,
        shippable_only: bool = False,
    ) -> list[SubitoListing]:
        """Risolve il codice tramite il ``title_resolver`` iniettato e cerca."""
        if self.title_resolver is None:
            raise RuntimeError("Nessun title_resolver configurato su SubitoScraper.")

        resolved_title = self.title_resolver(code)
        if not resolved_title:
            logger.info("Nessun titolo risolto per il codice %r.", code)
            return []

        logger.info("Codice %r risolto in %r", code, resolved_title)
        return self.search_by_query(
            resolved_title,
            limit=limit,
            category=category,
            shippable_only=shippable_only,
            use_fallback=True,
        )


class SubitoBrowseScraper:
    """Adapter Subito: risolve il titolo con una callback e produce ``Listing``."""

    marketplace_name = "Subito"

    def __init__(
        self,
        config: Optional[SubitoScraperConfig] = None,
        *,
        category: Optional[str] = None,
        shippable_only: bool = False,
        title_resolver: Optional[TitleResolver] = None,
        scraper: Optional[SubitoScraper] = None,
    ) -> None:
        self.config = config or SubitoScraperConfig()
        self.category = category
        self.shippable_only = shippable_only
        self.title_resolver = title_resolver
        self._scraper = scraper

    @property
    def scraper(self) -> SubitoScraper:
        if self._scraper is None:
            self._scraper = SubitoScraper(
                config=self.config, title_resolver=self.title_resolver
            )
        return self._scraper

    def close(self) -> None:
        if self._scraper is not None:
            self._scraper.close()

    def find(self, identifier: str, limit: int = 200) -> list[Listing]:
        """Risolve ``identifier`` in titolo e restituisce gli annunci trovati."""
        target = str(identifier or "").strip()
        if not target or limit <= 0:
            return []
        if self.title_resolver is None:
            logger.info("Subito: nessun title_resolver configurato")
            return []

        title = self.title_resolver(target)
        if not title or not title.strip():
            logger.info("Subito: nessun titolo risolto per %s", target)
            return []

        results = self.scraper.search_by_query(
            title,
            limit=limit,
            category=self.category,
            shippable_only=self.shippable_only,
        )
        return self._to_listings(results, target, limit)

    def _to_listings(
        self, results: list[SubitoListing], identifier: str, limit: int
    ) -> list[Listing]:
        listings: list[Listing] = []
        for item in results:
            listing = self._to_listing(item, identifier)
            if listing is not None:
                listings.append(listing)
        listings.sort(key=lambda listing: listing.price)
        return listings[:limit]

    def _to_listing(self, item: SubitoListing, identifier: str) -> Listing | None:
        if item.price is None:
            return None
        try:
            price = Decimal(str(item.price))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if price < 0:
            return None

        try:
            return Listing(
                title=item.title,
                url=item.url,
                price=price,
                currency="EUR",
                identifier=identifier,
                shipping_cost=None,
                marketplace=self.marketplace_name,
                raw=item.to_dict(),
            )
        except ValueError as exc:
            logger.debug("Annuncio Subito scartato per %s: %s", identifier, exc)
            return None
