# identifier-tools

Normalizzazione, validazione e ricerca di ISBN/EAN/UPC. Nessuna dipendenza
esterna.

## Uso

```python
from identifier_tools import normalize_identifier, find_isbns, same_identifier

normalize_identifier("978-0-306-40615-7")  # "9780306406157"
normalize_identifier("0306406152")         # "9780306406157" (ISBN-10 -> 13)
find_isbns("Primo 9780306406157 e 0306406152")  # ["9780306406157", "0306406152"]
same_identifier("0306406152", "9780306406157")  # True
```

## Funzioni

- `normalize_identifier(value)`: EAN-13/ISBN-13/EAN-8 canonico o `None`.
- `normalize_isbn(value)`: conserva ISBN-10, valida ISBN-13.
- `find_isbns(text)` / `find_isbn(text)`: codici validi trovati nel testo.
- `identifier_kind(value)`: `"isbn"` (978/979) o `"ean"`.
- `same_identifier(a, b)`: confronto tra forme normalizzate.
- `to_ean13(value)`: forma canonica EAN-13 (EAN-8 restano a 8 cifre).
- `isbn13_for_comparison(value)`: ISBN-13 equivalente anche da ISBN-10.

## Variabili d'ambiente

Nessuna.
