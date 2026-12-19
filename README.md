# gp-modules

Collezione di moduli Python **standalone** estratti dal progetto GP Arbitrage:
ogni cartella è un piccolo progetto autonomo, copiabile in qualsiasi altro
repository, senza import dal progetto di origine né tra moduli.

Regole comuni a tutti i moduli:

- nessun import dal progetto GP Arbitrage né da altre cartelle di `gp-modules`;
- API generiche: query testuali libere, identificatori scelti dal chiamante,
  callback/sessioni iniettate, nessuna regola di dominio (libri/ISBN) né
  percorso hardcoded;
- dataclass locali minimali (`Listing`) con payload originale in `raw`;
- test offline eseguibili senza rete né credenziali;
- `pyproject.toml` con le sole dipendenze necessarie e `README.md` con uso ed
  eventuali variabili d'ambiente.

Per usare un modulo: copia la sua cartella nel tuo progetto (oppure
`pip install ./<cartella>`) e importa il file `.py` che contiene.

## Moduli

| Cartella | File / classi | Dipendenze | Env | Stato |
|---|---|---|---|---|
| `rate-limit/` | `rate_limit.py`: `AdaptiveDelay` | nessuna | — | Fase 1 |
| `identifier-tools/` | `identifier_tools.py`: `normalize_identifier`, `find_isbns`, ... | nessuna | — | Fase 1 |
| `sqlite-database/` | `sqlite_database.py`: `Database` | nessuna | — | Fase 1 |
| `http-scraper-base/` | `http_scraper_base.py`: `MarketplaceScraper`, `MarketplaceError` | `curl-cffi` | — | Fase 1 |
| `vinted-scraper/` | `vinted.py`: `VintedBrowseScraper`, `Listing` | `vinted-scraper` | — | Fase 2 |
| `ebay-scraper/` | `ebay.py`: `EbayBrowseScraper`, `Listing` | `curl-cffi` | `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET`, `EBAY_ENVIRONMENT` | Fase 2 |
| `subito-scraper/` | `subito.py`: `SubitoScraper`, `SubitoBrowseScraper`, `Listing` | `curl-cffi` | — | Fase 2 |
| `momox-client/` | `momox.py`: `MomoxClient`, `Quote`, `BuybackProvider` | `curl-cffi` | `MOMOX_API_TOKEN`, `MOMOX_CLIENT_VERSION` | Fase 3 |
| `medimops-catalog/` | `medimops.py`: `MedimopsCatalogClient`, `harvest_catalogs`, parser | `beautifulsoup4`, `curl-cffi` | — | Fase 4 |
| `paged-harvester/` | `paged_harvester.py`: `PagedHarvester` | nessuna | — | Fase 4 |
| `code-registry/` | `code_registry.py`: `CodeRegistry` | nessuna | — | Fase 5 |
| `market-store/` | `market_store.py`: `MarketDatabase`, `Listing`, `BuybackQuote`, `Opportunity` | nessuna | — | Fase 5 |
| `money-ledger/` | `money_ledger.py`: `BusinessDatabase`, `Purchase`, `Sale`, `Expense`, calcoli | nessuna | — | Fase 5 |
| `sqlite-backup/` | `sqlite_backup.py`: `backup_database`, `backup_databases`, `backup_overview` | nessuna | — | Fase 5 |
| `triage/` | `triage.py`: `decide`, `TriageSettings`, `latest_valuations` | nessuna | — | Fase 5 |
| `title-lookup/` | `title_lookup.py`: `TitleIsbnResolver`, `TitleMatch` | `requests` | `GOOGLE_BOOKS_API_KEY` (opz.) | Fase 6 |
| `product-lookup/` | `product_lookup.py`: `resolve_title` | `requests` | `GOOGLE_BOOKS_API_KEY` (opz.) | Fase 6 |

## Esclusioni

Non fanno parte di `gp-modules`: dashboard, CLI, pipeline libri/media/discovery,
gli harvester specifici libri e i loro preset (usati solo come pattern per
`paged-harvester`), la configurazione centrale, l'import di formati legacy
specifici e i dati live. Ogni modulo espone solo parametri, callback e
dataclass locali minimali; il comportamento specifico lo decide il chiamante.

## Verifica

Dentro ogni cartella:

```bash
python -m compileall -q .
python -m pytest -q
```

Controllo di indipendenza dalla radice di `gp-modules`:

```powershell
Get-ChildItem -Recurse -Filter *.py | Select-String "arbitrage\."
```
