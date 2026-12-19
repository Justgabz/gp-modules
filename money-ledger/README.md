# money-ledger

Registro economico su SQLite e calcoli di redditività, solo standard library.
Contiene modelli minimali (`Purchase`, `Sale`, `Expense`), formule pure
(incasso lordo/netto, COGS, margine, utile netto, ROI) e il repository
`BusinessDatabase` con report e serie mensile.

## Uso

```python
from datetime import date
from decimal import Decimal
from money_ledger import BusinessDatabase, Expense, Purchase, Sale, report_to_dict

db = BusinessDatabase("data/business.db").initialize()

purchase_id = db.add_purchase(Purchase(
    market="libri", purchased_on=date(2026, 3, 1), title="Libro",
    quantity=2, unit_cost=Decimal("5.00"), shipping_cost=Decimal("2.00"),
))
db.add_sale(Sale(
    market="libri", sold_on=date(2026, 3, 2), title="Libro", quantity=1,
    gross_amount=Decimal("20.00"), shipping_charged=Decimal("3.00"),
    marketplace_fees=Decimal("2.00"), shipping_cost=Decimal("2.00"),
    purchase_id=purchase_id,
))
db.add_expense(Expense(spent_on=date(2026, 3, 3), amount=Decimal("1.50")))

report = db.report()                  # filtrando per market: db.report("libri")
print(report.net_profit, report.roi)
print(report_to_dict(report))         # dict serializzabile (Decimal -> stringhe)
print(db.monthly_series())            # serie mensile con le stesse formule
print(db.summary(), db.activity())
```

- `market` è un'etichetta libera (default `""`); `identifier` è opzionale e
  senza vincoli di formato.
- `Sale` accetta `purchase_id` oppure `cost_basis`, non entrambi; le vendite
  collegate sono riconciliate per quantità e mercato; le vendite `cancelled`
  non contano.
- `status`: `pending | paid | cancelled`; gli importi sono `Decimal` non
  negativi.
- `calculate_sale`, `allocate_cost`, `safe_ratio`, `money`, `build_report`,
  `report_to_dict` sono funzioni pure usabili senza database.
- `to_cents`/`from_cents` e `Database` (WAL, transazioni, sola lettura) sono
  inclusi per riuso.

## Variabili d'ambiente

Nessuna.
