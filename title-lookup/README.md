# title-lookup

Risoluzione di un titolo in ISBN tramite cataloghi pubblici (Google Books,
Open Library), con matching prudente (somiglianza per token, anno, soglia) e
cache su disco. Sessione HTTP, sleep, chiave API, paese e percorso cache sono
parametri del costruttore: testabile offline.

## Uso

```python
from title_lookup import TitleIsbnResolver

with TitleIsbnResolver(
    "cache/title_isbn_cache.json",   # percorso cache obbligatorio
    source="auto",                   # "auto" | "google" | "openlibrary" | "none"
    delay=1.0,
    min_score=0.65,
    api_key=None,                    # default: env GOOGLE_BOOKS_API_KEY
    country="IT",                    # filtro paese Google Books ("" = nessuno)
) as resolver:
    match = resolver.resolve("Il nome della rosa")
    if match:
        print(match.isbn, match.title, match.source, match.score, match.year)

    matches = resolver.resolve_all("Il nome della rosa", limit=5)  # tutte le edizioni
```

- Un ISBN già presente nel titolo viene restituito subito (`source="titolo"`).
- I risultati (anche i "nessun match") vengono salvati nella cache JSON;
  `save()` / `close()` / context manager scrivono su disco in modo atomico.
- Errori di quota/rate-limit di un provider lo disabilitano per il resto
  dell'esecuzione e l'errore finisce in `resolver.last_error`.
- `providers` espone i provider attivi; `resolve_all(..., expand_cached=False)`
  evita di riespandere una voce cache nel vecchio formato a ISBN singolo.

Per i test: `session=...` (con `headers` dict e `get(url, params=..., timeout=...)`),
`sleep=lambda _: None`, `delay=0`, `cache_path=tmp_path / "cache.json"`.

## Variabili d'ambiente

- `GOOGLE_BOOKS_API_KEY` (opzionale): se presente e `api_key` non è passato,
  `source="auto"` interroga Google Books prima di Open Library.

## Limiti

La lista di stopword e il matching sono pensati per titoli di libri (in
particolare annunci in italiano): includono parole di rumore tipiche degli
annunci e preferiscono l'edizione italiana a parità di punteggio.
