# ebay-scraper

Scraper generico di annunci eBay tramite Browse API: ricerca testuale libera,
paginazione con deduplica, filtri parametrici, sessione iniettabile per test
offline/replay.

## Uso

```python
from ebay import EbayBrowseScraper, Listing

scraper = EbayBrowseScraper(
    client_id="...",              # default: env EBAY_CLIENT_ID
    client_secret="...",          # default: env EBAY_CLIENT_SECRET
    marketplace_id="EBAY_IT",     # default
    environment="production",     # "production" | "sandbox"; env EBAY_ENVIRONMENT
)
listings: list[Listing] = scraper.search(
    "harry potter",
    limit=50,
    identifier="item-1",          # valore libero copiato in Listing.identifier
    max_price=20,
    min_price=0,
    category_ids=None,            # nessuna categoria di default
    currency="EUR",
    condition="USED_EXCELLENT|USED_VERY_GOOD|USED_GOOD|USED_ACCEPTABLE",
    buying_options=("FIXED_PRICE",),
    sort="bestMatch",
)
```

`find(target, limit=200)` è una scorciatoia: cerca `target`, ordina per prezzo e
usa `target` come identificatore.

`Listing` è una dataclass locale minimale: `title`, `url`, `price` (Decimal),
`currency`, `identifier`, `shipping_cost`, `marketplace`, `raw` (item summary
originale di eBay).

Per i test: passare `session=...` (oggetto con `request(method, url, **kwargs)`),
`delay_range=(0, 0)`, `sleep=...`, `rng=...`.

## Variabili d'ambiente

- `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET`: credenziali applicazione eBay (in
  alternativa gli argomenti del costruttore).
- `EBAY_ENVIRONMENT`: `production` (default) o `sandbox`.

Le credenziali non vengono mai scritte su disco né loggate; il token OAuth viene
tenuto in memoria e riusato.
