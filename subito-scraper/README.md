# subito-scraper

Scraper generico di annunci Subito.it tramite l'API interna Hades (`curl_cffi`):
ricerca testuale con accorciamento progressivo della query, retry/backoff,
blacklist opzionale, risoluzione `codice -> titolo` tramite callback iniettata.

## Uso

```python
from subito import SubitoBrowseScraper, SubitoScraper, SubitoScraperConfig

# Ricerca diretta per testo
config = SubitoScraperConfig(
    impersonate="chrome",
    timeout=15.0,
    max_retries=3,
    retry_backoff=2.0,
    min_delay=0.6,
    max_delay=1.4,
    blacklist_pattern=r"\b(cerco|scambio|pdf|ebook)\b",  # opzionale, None = nessun filtro
)
with SubitoScraper(config) as scraper:
    ads = scraper.search_by_query("harry potter", limit=30, category="37")

# Adapter con risoluzione codice -> titolo
def resolver(code: str) -> str | None:
    return my_titles.get(code)

adapter = SubitoBrowseScraper(
    config,
    category="37",
    shippable_only=True,
    title_resolver=resolver,
)
listings = adapter.find("9788804668237", limit=50)
adapter.close()
```

`SubitoBrowseScraper.find(identifier, limit=200)` chiama `title_resolver` e poi
`search_by_query`; senza `title_resolver` restituisce `[]`. `SubitoListing` è la
riga grezza normalizzata; `Listing` è la dataclass locale minimale con
`title`, `url`, `price` (Decimal), `currency`, `identifier`, `shipping_cost`,
`marketplace`, `raw` (dict di `SubitoListing`).

`SubitoScraper` offre anche `search_by_code(code, ...)`, `build_candidate_queries(title)`
e `close()` / context manager.

## Variabili d'ambiente

Nessuna.
