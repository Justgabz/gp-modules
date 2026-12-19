# http-scraper-base

Base astratta per scraper HTTP di marketplace: sessione `curl_cffi` (default
`impersonate="chrome"`), ritardo tra richieste, `User-Agent` casuale, callback
di progresso. La sessione è iniettabile per test offline/replay.

## Uso

```python
from http_scraper_base import MarketplaceError, MarketplaceScraper

class MyScraper(MarketplaceScraper):
    def search(self, query: str) -> list[dict]:
        response = self.request("GET", "https://example.test/search", params={"q": query})
        response.raise_for_status()
        return response.json()["items"]

scraper = MyScraper(
    delay_range=(0.5, 1.0),
    progress_callback=print,
    session=my_session,   # opzionale
)
```

## API

- `MarketplaceError(RuntimeError)`: errore generico del marketplace.
- `MarketplaceScraper(session=None, delay_range=(0.5, 1.0), sleep=time.sleep, rng=random, progress_callback=None)`.
- `request(method, url, **kwargs)`: inietta `User-Agent` se assente, dorme
  `uniform(*delay_range)` tra richieste consecutive (non prima della prima),
  chiama `session.request(..., timeout=20)`.
- `report(message)`: inoltra al `progress_callback`.
- `search(...)`: astratto, da implementare restituendo annunci normalizzati.

## Variabili d'ambiente

Nessuna (le credenziali, se servono, le gestisce la sottoclasse).
