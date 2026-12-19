# market-store

Repository SQLite (solo standard library) per i dati di un singolo mercato:
valutazioni correnti e storico, annunci, occasioni, stato delle ricerche e
candidati scoperti. Il percorso del database è fornito dal chiamante; gli
identificatori sono stringhe libere non vuote.

## Uso

```python
from datetime import datetime, timezone
from decimal import Decimal
from market_store import BuybackQuote, Listing, MarketDatabase, Opportunity

db = MarketDatabase("data/market.db").initialize()

db.upsert_valuation(BuybackQuote(
    provider="Momox", identifier="9780306406157",
    price=Decimal("12.50"), title="Libro", item_type="book",
    checked_at=datetime.now(timezone.utc),
))
db.save_listing("9780306406157", Listing(
    title="Libro", url="https://example.test/a", price=Decimal("5.00"),
    identifier="9780306406157", marketplace="eBay",
    shipping_cost=Decimal("2.00"),
))
db.replace_opportunities("9780306406157", [Opportunity(
    identifier="9780306406157", title="Libro", marketplace="eBay",
    url="https://example.test/a", buy_price=Decimal("5.00"),
    buyback_price=Decimal("20.00"), packaging=Decimal("0.20"),
)])
db.mark_searched("9780306406157", "ebay")

print(db.summary())            # conteggi, totali, by_status, by_type
print(db.opportunity_records())# occasioni ordinate per net_margin
print(db.activity())           # freschezza, distribuzione, migliore occasione
```

`save_listing`/`save_listings` accettano qualsiasi oggetto con gli attributi
`title, url, price, currency, identifier, shipping_cost, marketplace` (anche le
dataclass locali: `Listing`, `BuybackQuote` con `raw` opzionale, `Opportunity`).
In lettura non si crea nulla: `MarketDatabase(path, read_only=True)` apre in
sola lettura le query; `initialize()` va chiamato esplicitamente in scrittura.

## Metodi principali

- Valutazioni: `upsert_valuation`, `get_valuation`, `get_valuation_record`,
  `valuation_records` (storico in `valuation_history`).
- Annunci: `save_listing`, `save_listings`, `listings_for`, `listing_records`.
- Occasioni: `add_opportunity`, `replace_opportunities`, `opportunity_records`.
- Stato ricerche: `mark_searched`, `searched_marketplaces`, `clear_search_state`.
- Candidati: `save_harvest_candidate`, `harvest_candidates`.
- Riepiloghi: `summary`, `activity`.
- Utility: `to_cents`, `from_cents`, `Database` (WAL, transazioni, sola lettura).

## Variabili d'ambiente

Nessuna.
