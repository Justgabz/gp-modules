# triage

Decisione pura dello stato di un codice (`candidate`, `watch`, `dormant`,
`no_offer`, `error`) e della data di prossima revisione, a partire da stato e
prezzo di una valutazione. Nessuna dipendenza esterna.

## Uso

```python
from datetime import datetime, timezone
from triage import TriageDecision, TriageSettings, decide, latest_valuations

decision: TriageDecision = decide(
    status="offer",                 # "offer" | "no_offer" | "error"
    price_eur=9.50,
    min_buyback_price=8.0,          # soglia del tuo mercato
    checked_at=datetime.now(timezone.utc),
    settings=TriageSettings(),      # opzionale
)
print(decision.state, decision.review_after, decision.reason)

# Lettura sola dell'ultima valutazione da un DB con tabella valuations
rows = latest_valuations("data/market.db")
```

Fasce (default di `TriageSettings`): `price >= soglia` → `candidate` (14 giorni);
`>= soglia * watch_ratio` (0.375) → `watch` (30 giorni); `>= soglia *
dormant_ratio` (0.0625) → `dormant` (90 giorni); sotto → `dormant` (180 giorni).
`no_offer` o prezzo assente → `no_offer` (120 giorni); `error` → `error` (1
giorno). Tutti i valori sono campi di `TriageSettings`.

## API

- `decide(*, status, price_eur, min_buyback_price, checked_at, settings=None)`.
- `latest_valuations(database)`: legge in sola lettura `identifier, status,
  price_cents, title, checked_at` dalla tabella `valuations`; `[]` se il file
  non esiste.

## Variabili d'ambiente

Nessuna.
