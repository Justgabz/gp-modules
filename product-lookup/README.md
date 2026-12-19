# product-lookup

Risoluzione del titolo di un prodotto da EAN/ISBN/UPC: prova il client di
riacquisto iniettato (qualunque oggetto con `lookup(identifier)` che restituisca
un `.title`) e, per gli ISBN, fa fallback su Google Books e Open Library.

## Uso

```python
from product_lookup import resolve_title

title = resolve_title(
    "9788804668237",
    momox_client=my_client,          # opzionale; senza client si salta Momox
    session=my_session,              # opzionale; default requests.Session()
    google_api_key=None,             # default: env GOOGLE_BOOKS_API_KEY
    timeout=20.0,
)
print(title)  # "Il nome della rosa - Edizione speciale" oppure None
```

- L'identificatore viene normalizzato (ISBN-10 -> ISBN-13, UPC-12 con prefisso
  0, EAN-8 invariato); un valore non valido restituisce `None` senza chiamate.
- Per gli ISBN prova sia la forma ISBN-13 sia ISBN-10; Google Books viene
  interrogato con `isbn:<codice>`, poi Open Library (`/isbn/{isbn}.json`,
  `search.json`, `api/books`).
- Errori di rete/HTTP vengono ignorati e si passa al provider successivo.

## Variabili d'ambiente

- `GOOGLE_BOOKS_API_KEY` (opzionale): chiave Google Books se `google_api_key`
  non è passato. Viene inviata come parametro `key` della richiesta.

## Note

Il client di riacquisto non è importato automaticamente: passalo tu (ad esempio
il `MomoxClient` del modulo `momox-client`).
