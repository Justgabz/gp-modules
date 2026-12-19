# vinted-scraper

Scraper generico di annunci Vinted: ricerca testuale libera, paginazione con
deduplica e stop su pagine ripetute, client iniettabile per test offline.

## Uso

```python
from vinted import VintedBrowseScraper, Listing

scraper = VintedBrowseScraper(
    domain="https://www.vinted.it",   # default
    max_pages=3,
    per_page=96,
    request_delay=0.5,
)
listings: list[Listing] = scraper.search("harry potter", max_price=20)
for item in listings:
    print(item.title, item.price, item.url, item.raw)
```

`search(query, max_price=None, on_page=None, identifier=None)` restituisce
`list[Listing]`; `on_page(page_number, item_count)` viene chiamata per pagina.
`identifier` è un valore libero del chiamante copiato in `Listing.identifier`
(default: `query`). `find(target, limit=200)` è una scorciatoia.

`Listing` è una dataclass locale minimale: `title`, `url`, `price` (Decimal),
`currency`, `identifier`, `shipping_cost`, `marketplace`, `raw` (payload
originale dell'annuncio).

Per i test: passare `client=...` (oggetto con metodo `search(params)`).

## Variabili d'ambiente

Nessuna: dominio e parametri sono argomenti del costruttore.

## Limiti noti

Il client esterno (`vinted-scraper`) apre la sessione HTTP nel costruttore e
può fallire con `RuntimeError: Cannot fetch session ... status code: 403 ...`
per blocco anti-bot/rate-limit di Vinted. L'eccezione va gestita da chi chiama
(es. retry con pausa o fallback su altri scraper).
