# sqlite-database

Wrapper SQLite minimale (solo standard library): WAL, foreign key, transazioni
e apertura in sola lettura.

## Uso

```python
from sqlite_database import Database

db = Database("data/app.db")               # crea la cartella se manca
with db.transaction() as conn:
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO items (name) VALUES (?)", ("a",))

db.table_exists("items")                    # True
db.scalar("SELECT COUNT(*) FROM items")     # 1
db.query("SELECT * FROM items")             # list[sqlite3.Row]
rownames = [row["name"] for row in db.query("SELECT name FROM items")]

read_only = Database("data/app.db", read_only=True)
read_only.query("SELECT * FROM items")      # nessuna scrittura possibile
```

## Metodi

- `connect()`: connessione con `row_factory = sqlite3.Row`; in sola lettura usa
  l'URI `mode=ro` e `PRAGMA query_only = ON`.
- `transaction()`: context manager con commit/rollback; errore in sola lettura.
- `query(sql, params)` / `query_one(sql, params)`.
- `execute(sql, params)`: esegue in transazione e restituisce `lastrowid`.
- `scalar(sql, params)`: prima colonna della prima riga o `None`.
- `table_exists(name)`.

## Variabili d'ambiente

Nessuna.
