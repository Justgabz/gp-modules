# medimops-catalog

Parser e crawler dei cataloghi Medimops: scopre codici prodotto (EAN/ISBN) da
una sorgente paginata, senza database, mercati o file di output. La persistenza
è delegata a una callback `accept`.

## Uso

```python
from medimops import (
    MedimopsCatalogClient,
    CATALOGS,
    CatalogTarget,
    harvest_catalogs,
    select_catalogs,
)

client = MedimopsCatalogClient(min_delay=0.2, max_delay=1.5, timeout=20, retries=3)
targets = select_catalogs(["games", "music"])          # oppure [CatalogTarget(...)]
accepted = set()

def accept(target, item, identifier):
    if identifier in accepted:
        return False                                    # duplicato
    accepted.add(identifier)
    # qui il chiamante salva item/identifier dove vuole
    return True

outcome = harvest_catalogs(
    client,
    targets,
    accept,
    limit=100,             # 0 = nessun limite
    batch_size=50,
    max_pages=0,           # 0 = tutte le pagine
    progress=print,
    normalize_code=None,   # opzionale: str -> str | None
)
print(outcome.stats.new_items, outcome.stats.duplicates, outcome.stats.interrupted)
```

- `CATALOGS` sono **dati di esempio** (10 `CatalogTarget`); puoi costruirne di
  tuoi con `CatalogTarget(key, name, category, market, search_url,
  allowed_prefixes=(), min_list_price=None, profit_hint="")`.
- `harvest_catalogs` alterna i cataloghi finché esauriti, `limit`, o Ctrl+C
  (interruzione gestita e restituita in `stats.interrupted`).
- `normalize_code(code) -> str | None`: callback di normalizzazione/validazione;
  default = strip e scarto dei valori vuoti. Un `None` incrementa
  `stats.skipped_invalid`.
- `min_list_price`: scarta prodotti senza prezzo o sotto soglia
  (`skipped_filter`); `allowed_prefixes`: filtra i codici per prefisso.
- `parse_catalog_page(html)`, `parse_product_page(html, url, category)` e
  `catalog_page_url(url, page)` sono funzioni pure testabili offline.
- `select_catalogs(tokens, exclude_categories=())`: selezione per indice
  1-based, chiave, categoria o mercato.

Per i test: passare `session=...` (oggetto con `get(url, timeout=...)` che
restituisce `text` e `status_code`) e `sleeper=lambda _: None`.

## Variabili d'ambiente

Nessuna. Sessione, delay, timeout e retry sono argomenti del costruttore.
