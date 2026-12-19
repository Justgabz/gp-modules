# code-registry

Registro trasversale di codici su SQLite (solo standard library): indice unico
di ogni codice trovato da una fonte, con provenienza, prima/ultima apparizione,
mercato e stato. Non contiene prezzi. Lo stato di triage non viene mai
sovrascritto dalle registrazioni.

## Uso

```python
from code_registry import CodeRegistry, register_codes

registry = CodeRegistry("data/registry/codes.db")   # percorso obbligatorio
registry.register(
    [("9788821457142", "Titolo"), ("SKU-001", "Altro")],
    market="books",
    source="harvest:medimops",
)
registry.commit()
print(registry.summary())          # {"path", "identifiers", "states", "markets"}
print(registry.export(state="new", market="books"))
registry.close()

# Scorciatoia che registra e salva subito:
register_codes([("9788821457142", "Titolo")], market="books", source="cli", path="data/codes.db")
```

Callback opzionali:

- `normalize(value) -> str | None` (anche `CodeRegistry(..., normalize=...)`):
  normalizza/valida il codice; `None` incrementa `invalid`. Default: strip e
  scarto dei valori vuoti.
- `classify(code, markets) -> str` (anche `classify=...`): decide il campo
  `market` del nuovo codice. Default: primo mercato in ordine alfabetico
  (`classify_market`). Il mercato già assegnato viene conservato se il codice
  viene visto in un mercato già presente tra i suoi.

## Metodi

- `register(codes, *, market, source) -> RegisterResult(new, updated, invalid)`.
  Nuovi codici: `state = "new"` ed evento `discovered` in `code_events`; codici
  noti: aggiorna `sources`, `markets`, `last_seen_at` e titolo se mancava.
- `export(state=None, market=None)`, `summary()`, `commit()`, `rollback()`,
  `close()`.
- `register_codes(..., path=...)`: apertura, registrazione, commit e chiusura.

## Variabili d'ambiente

Nessuna.
