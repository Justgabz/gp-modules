"""Catalogo Medimops: scoperta di codici prodotto, non valutazione di riacquisto.

Medimops viene usato come sorgente di prodotti potenzialmente interessanti. Il
catalogo non dice quanto un servizio pagherà un articolo: produce soltanto i
codici (EAN/ISBN) che una pipeline di valutazione userà in un secondo momento.

Il client alterna i cataloghi configurati, processando ``batch_size`` prodotti
per catalogo a ogni giro. Continua finché i cataloghi sono esauriti, finché non
viene raggiunto ``limit`` oppure finché non arriva Ctrl+C. La persistenza è
delegata al chiamante tramite ``accept``: questo modulo non conosce database,
mercati o file di output.

I ``CATALOGS`` sono dati di esempio: ogni ``CatalogTarget`` definisce URL,
categoria, mercato e filtri; ``normalize_code`` e ``accept`` sono callback
iniettabili dal chiamante.
"""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from bs4 import BeautifulSoup
from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

__all__ = [
    "BASE_URL",
    "CATALOGS",
    "CatalogItem",
    "CatalogPage",
    "CatalogRun",
    "CatalogRunState",
    "CatalogTarget",
    "HarvestOutcome",
    "HarvestStats",
    "MediaCategory",
    "MedimopsCatalogClient",
    "catalog_page_url",
    "catalogs_overview",
    "format_duration",
    "harvest_catalogs",
    "parse_catalog_page",
    "parse_product_page",
    "select_catalogs",
]

MediaCategory = Literal["books", "music", "movies", "games"]
Progress = Callable[[str], None]
AcceptItem = Callable[["CatalogTarget", "CatalogItem", str], bool]
CodeNormalizer = Callable[[str], str | None]

BASE_URL = "https://www.medimops.de"
RETRYABLE_STATUS = {403, 408, 425, 429, 500, 502, 503, 504}
PRODUCT_PATH = re.compile(r"-M0[0-9A-Z]+\.html")
PRODUCT_ID = re.compile(r"-M0([0-9A-Z]+)\.html")
JSON_PRODUCT_TYPES = {"Product", "Book", "MusicAlbum", "Movie", "VideoGame"}


@dataclass(frozen=True)
class CatalogTarget:
    """Un catalogo Medimops e il mercato interno in cui va salvato.

    ``min_list_price`` è un filtro di redditività: scarta i prodotti con prezzo
    di listino troppo basso, che difficilmente lasciano margine dopo l'acquisto.
    ``allowed_prefixes`` limita i codici a prefissi ammessi (vuoto = nessun
    filtro). ``profit_hint`` registra l'euristica usata per scegliere il
    catalogo, così finisce nelle note del candidato ed è verificabile a
    posteriori.
    """

    key: str
    name: str
    category: str
    market: str
    search_url: str
    allowed_prefixes: tuple[str, ...] = ()
    min_list_price: Decimal | None = None
    profit_hint: str = ""


def _medimops_search(category_url: str, query: str) -> str:
    return f"{category_url}?fcIsSearch=1&searchparam={query}"


GAMES_URL = "https://www.medimops.de/spiele-C0300992/"
MUSIC_URL = "https://www.medimops.de/musik-C0255882/"
MOVIES_URL = "https://www.medimops.de/filme-C0284266/"
BOOKS_URL = "https://www.medimops.de/buecher-italienische-buecher-C052876011/"

HIGH_VALUE_HINT = "alto valore di listino, facile svendita usato"
FRANCHISE_HINT = "titolo di franchising molto cercato, usato spesso svenduto"
COLLECTOR_HINT = "edizione collezionabile, prezzo usato spesso inferiore al valore"

CATALOGS: tuple[CatalogTarget, ...] = (
    CatalogTarget(
        key="games-switch",
        name="Videogiochi Nintendo Switch",
        category="games",
        market="games",
        search_url=_medimops_search(GAMES_URL, "nintendo+switch+spiel"),
        min_list_price=Decimal("15.00"),
        profit_hint=FRANCHISE_HINT,
    ),
    CatalogTarget(
        key="games-ps5",
        name="Videogiochi PlayStation 5",
        category="games",
        market="games",
        search_url=_medimops_search(GAMES_URL, "playstation+5+spiel"),
        min_list_price=Decimal("15.00"),
        profit_hint=FRANCHISE_HINT,
    ),
    CatalogTarget(
        key="games-xbox",
        name="Videogiochi Xbox Series",
        category="games",
        market="games",
        search_url=_medimops_search(GAMES_URL, "xbox+series+x+spiel"),
        min_list_price=Decimal("15.00"),
        profit_hint=FRANCHISE_HINT,
    ),
    CatalogTarget(
        key="music-iron-maiden",
        name="CD Musicali (Iron Maiden)",
        category="music",
        market="cd",
        search_url=_medimops_search(MUSIC_URL, "iron+maiden+cd"),
        min_list_price=Decimal("10.00"),
        profit_hint=FRANCHISE_HINT,
    ),
    CatalogTarget(
        key="music-cd-boxset",
        name="CD box set e edizioni deluxe",
        category="music",
        market="cd",
        search_url=_medimops_search(MUSIC_URL, "cd+box+set+limited+edition"),
        min_list_price=Decimal("20.00"),
        profit_hint=COLLECTOR_HINT,
    ),
    CatalogTarget(
        key="vinyl-schallplatte",
        name="Vinili e LP",
        category="music",
        market="vinyl",
        search_url=_medimops_search(MUSIC_URL, "vinyl+schallplatte+lp"),
        min_list_price=Decimal("15.00"),
        profit_hint=COLLECTOR_HINT,
    ),
    CatalogTarget(
        key="movies-dvd",
        name="DVD (film)",
        category="movies",
        market="dvd",
        search_url=MOVIES_URL,
        min_list_price=Decimal("10.00"),
        profit_hint=HIGH_VALUE_HINT,
    ),
    CatalogTarget(
        key="movies-blu-ray-box",
        name="Blu-ray, 4K e cofanetti",
        category="movies",
        market="dvd",
        search_url=_medimops_search(MOVIES_URL, "blu-ray+4k+boxset"),
        min_list_price=Decimal("20.00"),
        profit_hint=COLLECTOR_HINT,
    ),
    CatalogTarget(
        key="books-italian",
        name="Libri Italiani",
        category="books",
        market="books",
        search_url=BOOKS_URL,
        allowed_prefixes=("97888", "88"),
    ),
    CatalogTarget(
        key="books-bestseller",
        name="Libri bestseller ad alto listino",
        category="books",
        market="books",
        search_url=_medimops_search(BOOKS_URL, "bestseller+italiano"),
        allowed_prefixes=("97888", "88"),
        min_list_price=Decimal("18.00"),
        profit_hint=HIGH_VALUE_HINT,
    ),
)


@dataclass(frozen=True)
class CatalogItem:
    """Prodotto estratto da una pagina Medimops."""

    code: str
    asin_or_id: str
    title: str
    brand: str
    category: str
    price: Decimal | None
    product_url: str


@dataclass
class CatalogPage:
    urls: list[str]
    result_count: int | None = None
    last_page: int | None = None
    unavailable_fallback: bool = False


@dataclass
class HarvestStats:
    new_items: int = 0
    duplicates: int = 0
    skipped_no_code: int = 0
    skipped_filter: int = 0
    skipped_invalid: int = 0
    elapsed: float = 0.0
    interrupted: bool = False


@dataclass
class CatalogRun:
    target: CatalogTarget
    pages_fetched: int = 0
    accepted: int = 0
    exhausted: bool = False


@dataclass
class HarvestOutcome:
    stats: HarvestStats
    catalogs: list[CatalogRun]


def _clean_field(value: object) -> str:
    return " ".join(str(value).replace("\t", " ").replace("\n", " ").split())


def _clean_title(value: object) -> str:
    return _clean_field(value).replace("|", "/")


def format_duration(seconds: float) -> str:
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _results_count_changed(expected: int | None, current: int | None) -> bool:
    """Vero se il numero di risultati è cambiato in modo netto.

    Piccole variazioni possono capitare durante un crawl lungo; il fallback di
    Medimops ("aber keins ...") invece cambia completamente il conteggio.
    """
    if expected is None or current is None or expected == current:
        return False
    return abs(current - expected) > max(50, int(expected * 0.2))


def catalog_page_url(search_url: str, page: int) -> str:
    """Costruisce l'URL di catalogo.

    Medimops usa ``pgNr`` (0-based) per la paginazione; ``page`` non cambia i
    risultati. Le pagine partono da 1 lato nostro, da 0 lato Medimops.
    """
    page_number = max(0, page - 1)
    if re.search(r"[?&]pgNr=\d+", search_url):
        return re.sub(r"([?&])pgNr=\d+", rf"\g<1>pgNr={page_number}", search_url)
    if page <= 1:
        return search_url
    separator = "&" if "?" in search_url else "?"
    return f"{search_url}{separator}pgNr={page_number}"


def _decimal_price(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        price = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return price if price > 0 else None


def parse_catalog_page(html: str) -> CatalogPage:
    """Estrae link prodotto e metadati di una pagina di catalogo."""
    soup = BeautifulSoup(html, "html.parser")
    product_urls: list[str] = []
    seen: set[str] = set()

    for anchor in soup.find_all("a", href=PRODUCT_PATH):
        href = anchor.get("href", "")
        clean_href = href.split("?")[0].split("#")[0]
        full_url = (
            clean_href
            if clean_href.startswith("http")
            else f"{BASE_URL}{clean_href}"
        )
        if full_url not in seen:
            seen.add(full_url)
            product_urls.append(full_url)

    heading = soup.find("h1")
    heading_text = heading.get_text(" ", strip=True) if heading else ""
    count_match = re.search(r"(\d[\d.]*)\s+Treffer", heading_text)
    result_count = (
        int(count_match.group(1).replace(".", "")) if count_match else None
    )
    unavailable_fallback = "aber keins" in heading_text.lower()

    last_page: int | None = None
    pagination = soup.find(attrs={"data-testid": "pagination-container"})
    if pagination is not None:
        page_numbers: list[int] = []
        for link in pagination.find_all("a", href=True):
            page_match = re.search(r"[?&]pgNr=(\d+)", link["href"])
            if page_match:
                page_numbers.append(int(page_match.group(1)) + 1)
        if page_numbers:
            last_page = max(page_numbers)

    return CatalogPage(
        urls=product_urls,
        result_count=result_count,
        last_page=last_page,
        unavailable_fallback=unavailable_fallback,
    )


def parse_product_page(
    html: str, product_url: str, category: str
) -> CatalogItem | None:
    """Estrae EAN/ISBN, titolo, marca e prezzo da una pagina prodotto."""
    soup = BeautifulSoup(html, "html.parser")
    code: str | None = None
    title: str | None = None
    brand = ""
    price: Decimal | None = None

    match_url = PRODUCT_ID.search(product_url)
    asin_or_id = match_url.group(1) if match_url else ""

    # 1. JSON-LD: Medimops mette l'EAN-13 in "productID".
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            raw_json = (script.string or script.get_text() or "").strip()
            if not raw_json:
                continue

            data = json.loads(raw_json)
            items = data if isinstance(data, list) else [data]

            for obj in items:
                if not isinstance(obj, dict):
                    continue
                types = obj.get("@type")
                type_names = [types] if isinstance(types, str) else types or []
                if not any(name in JSON_PRODUCT_TYPES for name in type_names):
                    continue

                title = obj.get("name", title)
                code = (
                    obj.get("productID")
                    or obj.get("gtin13")
                    or obj.get("isbn")
                    or obj.get("gtin")
                )
                brand_obj = obj.get("brand", {})
                if isinstance(brand_obj, dict):
                    brand = brand_obj.get("name") or brand
                elif isinstance(brand_obj, str):
                    brand = brand_obj

                offers = obj.get("offers", {})
                if isinstance(offers, list) and offers:
                    offers = offers[0]
                if isinstance(offers, dict) and "price" in offers:
                    price = _decimal_price(offers["price"])
                if code:
                    code = str(code)
                    break
        except (json.JSONDecodeError, ValueError, TypeError):
            continue

    # 2. Fallback regex se il JSON-LD non contiene productID.
    if not code:
        text_match = re.search(r'"productID"\s*:\s*"(\d{12,13})"', html)
        if text_match:
            code = text_match.group(1)

    # 3. Fallback DOM: la tabella dettagli contiene "ISBN / EAN" e "Marke".
    if not title:
        heading = soup.find("h1")
        if heading:
            title = heading.get_text(" ", strip=True)

    if not code or not brand:
        for dt in soup.find_all("dt"):
            label = dt.get_text(" ", strip=True).lower()
            dd = dt.find_next_sibling("dd")
            if dd is None:
                continue
            value = dd.get_text(" ", strip=True)

            if not code and ("ean" in label or "isbn" in label):
                ean_match = re.search(r"\b(\d{12,13})\b", value)
                if ean_match:
                    code = ean_match.group(1)

            if not brand and label.startswith("marke"):
                brand = value

            if code and brand:
                break

    # 4. Fallback prezzo dal box principale (formato tedesco: 5,79 €).
    if price is None:
        price_element = soup.select_one('[class*="PriceBox_price"]')
        if price_element is not None:
            price_match = re.search(
                r"(\d+(?:\.\d{3})*,\d{2})",
                price_element.get_text(" ", strip=True),
            )
            if price_match:
                price = _decimal_price(
                    price_match.group(1).replace(".", "").replace(",", ".")
                )

    if not code:
        return None

    return CatalogItem(
        code=str(code).strip(),
        asin_or_id=asin_or_id,
        title=_clean_title(title or "Unknown Title"),
        brand=_clean_field(brand),
        category=category,
        price=price,
        product_url=product_url,
    )


class MedimopsCatalogClient:
    """Client HTTP con delay, retry e backoff per i cataloghi Medimops."""

    def __init__(
        self,
        *,
        min_delay: float = 0.2,
        max_delay: float = 1.5,
        timeout: float = 20.0,
        retries: int = 3,
        session: object | None = None,
        progress: Progress | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_delay < 0 or max_delay < min_delay:
            raise ValueError("Delay non validi: richiesto 0 <= min_delay <= max_delay")
        if timeout <= 0:
            raise ValueError("timeout deve essere maggiore di zero")
        if retries < 1:
            raise ValueError("retries deve essere almeno 1")
        self.session = session or requests.Session(impersonate="chrome120")
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.timeout = timeout
        self.retries = retries
        self._progress = progress or (lambda _message: None)
        self._sleep = sleeper

    def _emit(self, message: str) -> None:
        self._progress(message)

    def _wait(self, minimum: float = 0.0) -> None:
        self._sleep(max(minimum, random.uniform(self.min_delay, self.max_delay)))

    def _request(self, url: str) -> object | None:
        for attempt in range(1, self.retries + 1):
            self._wait()
            try:
                response = self.session.get(url, timeout=self.timeout)
            except RequestException as exc:
                self._emit(
                    f"  [WARN] Errore rete (tentativo {attempt}/{self.retries}): {exc}"
                )
            else:
                if response.status_code == 200:
                    return response
                if response.status_code not in RETRYABLE_STATUS:
                    self._emit(f"  [WARN] HTTP {response.status_code}: {url}")
                    return None
                self._emit(
                    f"  [WARN] HTTP {response.status_code} "
                    f"(tentativo {attempt}/{self.retries}): {url}"
                )

            if attempt < self.retries:
                backoff = min(30.0, 2.0**attempt) + random.uniform(0, 1)
                self._sleep(backoff)

        return None

    def fetch_catalog_page(self, search_url: str, page: int) -> CatalogPage | None:
        url = catalog_page_url(search_url, page)
        self._emit(f"[*] Catalogo pagina {page}: {url}")

        response = self._request(url)
        if response is None:
            return None

        parsed = parse_catalog_page(response.text)
        self._emit(
            f"    -> {len(parsed.urls)} link prodotto"
            + (
                f" | risultati ricerca: {parsed.result_count}"
                if parsed.result_count is not None
                else ""
            )
            + (
                f" | ultima pagina: {parsed.last_page}"
                if parsed.last_page is not None
                else ""
            )
        )
        return parsed

    def extract_item_from_product_page(
        self, product_url: str, category: str
    ) -> CatalogItem | None:
        response = self._request(product_url)
        if response is None:
            return None
        return parse_product_page(response.text, product_url, category)


class CatalogRunState:
    """Avanzamento di un catalogo durante il crawl alternato."""

    def __init__(self, target: CatalogTarget) -> None:
        self.target = target
        self.pending_urls: list[str] = []
        self.seen_urls: set[str] = set()
        self.next_page = 1
        self.pages_fetched = 0
        self.accepted = 0
        self.expected_results: int | None = None
        self.last_page: int | None = None
        self.exhausted = False

    @property
    def done(self) -> bool:
        return self.exhausted and not self.pending_urls

    def take_batch(
        self,
        client: MedimopsCatalogClient,
        batch_size: int,
        max_pages: int = 0,
        progress: Progress | None = None,
    ) -> list[str]:
        emit = progress or (lambda _message: None)

        while len(self.pending_urls) < batch_size and not self.exhausted:
            if self.last_page is not None and self.next_page > self.last_page:
                emit(
                    f"[*] {self.target.name}: raggiunta l'ultima pagina "
                    f"({self.last_page}), catalogo esaurito."
                )
                self.exhausted = True
                break

            if max_pages and self.pages_fetched >= max_pages:
                emit(
                    f"[*] {self.target.name}: raggiunto il limite di "
                    f"{max_pages} pagine per catalogo."
                )
                self.exhausted = True
                break

            page = self.next_page
            catalog_page = client.fetch_catalog_page(self.target.search_url, page)
            if catalog_page is None:
                emit(
                    f"[WARN] {self.target.name}: pagina {page} non leggibile, "
                    f"catalogo sospeso."
                )
                self.exhausted = True
                break

            if catalog_page.unavailable_fallback or _results_count_changed(
                self.expected_results, catalog_page.result_count
            ):
                reason = (
                    f"la ricerca ha {catalog_page.result_count} risultati "
                    f"invece di {self.expected_results}"
                    if catalog_page.result_count is not None
                    and self.expected_results is not None
                    else "la pagina non appartiene più alla ricerca originale"
                )
                emit(
                    f"[*] {self.target.name}: pagina {page} fuori dai risultati "
                    f"({reason}), catalogo esaurito."
                )
                self.exhausted = True
                break

            if self.expected_results is None:
                self.expected_results = catalog_page.result_count
            if self.last_page is None:
                self.last_page = catalog_page.last_page

            self.pages_fetched += 1
            self.next_page += 1

            if not catalog_page.urls:
                emit(
                    f"[*] {self.target.name}: nessun prodotto a pagina {page}, "
                    f"catalogo esaurito."
                )
                self.exhausted = True
                break

            new_urls = [url for url in catalog_page.urls if url not in self.seen_urls]
            if not new_urls:
                emit(
                    f"[*] {self.target.name}: pagina {page} senza nuovi link, "
                    f"catalogo esaurito."
                )
                self.exhausted = True
                break

            self.seen_urls.update(new_urls)
            self.pending_urls.extend(new_urls)

        batch = self.pending_urls[:batch_size]
        del self.pending_urls[:batch_size]
        return batch


def _default_normalize_code(code: str) -> str | None:
    cleaned = str(code or "").strip()
    return cleaned or None


def harvest_catalogs(
    client: MedimopsCatalogClient,
    targets: Sequence[CatalogTarget],
    accept: AcceptItem,
    *,
    limit: int = 0,
    batch_size: int = 100,
    max_pages: int = 0,
    progress: Progress | None = None,
    normalize_code: CodeNormalizer | None = None,
) -> HarvestOutcome:
    """Alterna i cataloghi fino a esaurimento, limite o Ctrl+C.

    ``accept`` riceve il catalogo, l'item estratto e l'identificatore
    normalizzato; restituisce ``True`` se il codice è nuovo e va conteggiato
    nel limite, ``False`` se è un duplicato. La funzione non scrive da sola:
    ogni salvataggio avviene dentro ``accept``. ``normalize_code`` è la callback
    opzionale di normalizzazione/validazione del codice (default: strip e
    rifiuto dei valori vuoti).
    """
    if limit < 0:
        raise ValueError("limit non può essere negativo")
    if batch_size <= 0:
        raise ValueError("batch_size deve essere maggiore di zero")
    if max_pages < 0:
        raise ValueError("max_pages non può essere negativo")

    emit = progress or (lambda _message: None)
    stats = HarvestStats()
    started_at = time.monotonic()
    states = [CatalogRunState(target) for target in targets]
    round_number = 0
    normalizer = normalize_code or _default_normalize_code

    try:
        while True:
            if limit and stats.new_items >= limit:
                emit(f"\n[*] Limite di {limit} nuovi codici raggiunto.")
                break

            active = [state for state in states if not state.done]
            if not active:
                emit("\n[*] Tutti i cataloghi sono esauriti.")
                break

            round_number += 1

            for state in states:
                if state.done:
                    continue
                if limit and stats.new_items >= limit:
                    break

                wanted = batch_size
                if limit:
                    wanted = min(batch_size, limit - stats.new_items)

                batch = state.take_batch(
                    client,
                    wanted,
                    max_pages=max_pages,
                    progress=emit,
                )
                if not batch:
                    continue

                emit(
                    f"\n--- Giro {round_number} | {state.target.name} | "
                    f"{len(batch)} prodotti | nuovi totali: {stats.new_items}"
                    + (f"/{limit}" if limit else "")
                    + " ---"
                )

                for url in batch:
                    if limit and stats.new_items >= limit:
                        break

                    item = client.extract_item_from_product_page(
                        url, category=state.target.category
                    )
                    if item is None:
                        stats.skipped_no_code += 1
                        emit(f"  [-] Nessun EAN/ISBN: {url}")
                        continue

                    identifier = normalizer(item.code)
                    if identifier is None:
                        stats.skipped_invalid += 1
                        emit(
                            f"  [-] Codice non valido ({item.code}): "
                            f"{item.title[:55]}"
                        )
                        continue

                    if state.target.min_list_price is not None:
                        price = item.price
                        if price is None or price < state.target.min_list_price:
                            stats.skipped_filter += 1
                            emit(
                                f"  [-] Sotto soglia valore: {identifier} | "
                                f"{item.title[:50]}"
                            )
                            continue

                    if state.target.allowed_prefixes and not identifier.startswith(
                        state.target.allowed_prefixes
                    ):
                        stats.skipped_filter += 1
                        emit(
                            f"  [-] Filtro prefisso codice: {identifier} | "
                            f"{item.title[:55]}"
                        )
                        continue

                    if not accept(state.target, item, identifier):
                        stats.duplicates += 1
                        emit(
                            f"  [=] Duplicato saltato: {identifier} | "
                            f"{item.title[:55]}"
                        )
                        continue

                    stats.new_items += 1
                    state.accepted += 1
                    price = f"{item.price:>6.2f}" if item.price is not None else "  n/d "
                    emit(
                        f"  [+] {identifier:<13} | {price} EUR | "
                        f"{item.title[:60]}"
                    )

    except KeyboardInterrupt:
        stats.interrupted = True
        emit("\n\n[!] Ctrl+C ricevuto: interrompo il crawling e salvo i risultati...")

    stats.elapsed = time.monotonic() - started_at
    catalogs = [
        CatalogRun(
            target=state.target,
            pages_fetched=state.pages_fetched,
            accepted=state.accepted,
            exhausted=state.done,
        )
        for state in states
    ]
    return HarvestOutcome(stats=stats, catalogs=catalogs)


def select_catalogs(
    tokens: Sequence[str] | None, *, exclude_categories: Sequence[str] = ()
) -> list[CatalogTarget]:
    """Seleziona i cataloghi per indice, chiave, categoria o mercato.

    Esempi di token validi: ``1``, ``games-switch``, ``music``, ``cd``, ``books``.
    Senza token restituisce tutti i cataloghi disponibili tranne quelli delle
    categorie in ``exclude_categories``. I token sono 1-based sull'elenco
    completo ``CATALOGS``.
    """
    excluded = {str(category).strip().lower() for category in exclude_categories}
    available = [
        target
        for target in CATALOGS
        if target.category.lower() not in excluded
    ]
    if not tokens:
        return available

    selected: list[CatalogTarget] = []
    for raw_token in tokens:
        for token in raw_token.split(","):
            cleaned = token.strip().lower()
            if not cleaned:
                continue

            if cleaned.isdigit():
                index = int(cleaned)
                if not 1 <= index <= len(CATALOGS):
                    raise ValueError(
                        f"indice catalogo non valido: {index} "
                        f"(disponibili: 1-{len(CATALOGS)})"
                    )
                matches = [CATALOGS[index - 1]]
            else:
                matches = [
                    target
                    for target in CATALOGS
                    if cleaned
                    in {
                        target.key.lower(),
                        target.category.lower(),
                        target.market.lower(),
                        target.name.lower(),
                    }
                ]
                if not matches:
                    raise ValueError(
                        f"catalogo sconosciuto: '{token}' "
                        f"(disponibili: "
                        f"{', '.join(target.key for target in CATALOGS)})"
                    )

            for target in matches:
                if target.category.lower() in excluded:
                    raise ValueError(
                        f"il catalogo '{target.key}' è escluso dalle categorie "
                        f"escluse: {', '.join(sorted(excluded))}"
                    )
                if target not in selected:
                    selected.append(target)

    if not selected:
        raise ValueError("nessun catalogo selezionato")
    return selected


def catalogs_overview() -> str:
    lines = ["Cataloghi Medimops disponibili:", ""]
    for index, target in enumerate(CATALOGS, start=1):
        price = (
            f"min {target.min_list_price:.2f} EUR"
            if target.min_list_price
            else "no min price"
        )
        lines.append(
            f"  {index}. [{target.category} -> {target.market}] "
            f"{target.name}  ({target.key})"
        )
        lines.append(f"     {target.search_url}")
        lines.append(f"     {price} | {target.profit_hint or 'nessuna euristica'}")
    lines.extend(
        [
            "",
            "Selezione: indici 1-based, chiavi, categorie (games, music, movies,",
            "books) o mercati (games, cd, dvd, vinyl, books). Più valori separati",
            "da virgola o spazio. Senza selezione: tutti i cataloghi.",
        ]
    )
    return "\n".join(lines)
