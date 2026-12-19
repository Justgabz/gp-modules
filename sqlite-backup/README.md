# sqlite-backup

Backup coerenti di database SQLite tramite `sqlite3.Connection.backup`: la copia
è consistente anche con file `-wal`/`-shm` attivi. Il file di destinazione viene
scritto in una posizione temporanea e poi spostato in modo atomico.

## Uso

```python
from datetime import datetime, timezone
from pathlib import Path
from sqlite_backup import (
    BackupError,
    backup_database,
    backup_databases,
    backup_overview,
)

# Copia singola
backup_database("data/app.db", "copies/app.db")

# Più database con un unico timestamp (i percorsi assenti sono segnalati)
result = backup_databases(
    ["data/markets/books.db", "data/business.db"],
    "data/backups",
    timestamp=datetime(2026, 3, 1, 12, 30, tzinfo=timezone.utc),
    names={Path("data/business.db").resolve(): "business"},
)
# {"created": n, "missing": n, "items": [...], "directory": ..., "timestamp": ...}

# Elenco dei backup esistenti (non crea nulla)
overview = backup_overview("data/backups")
print(overview["count"], overview["latest"])
```

## API

- `BackupError(RuntimeError)`: origine mancante, origine == destinazione o
  errore SQLite.
- `backup_database(source, destination) -> Path`.
- `backup_databases(paths, destination_dir, *, timestamp=None, names=None)`:
  file `<nome>-<YYYYMMDDTHHMMSSZ>.db`; deduplica i percorsi, salta i mancanti.
- `backup_overview(directory)`: elenco con dimensioni e date, più recente
  prima.

## Variabili d'ambiente

Nessuna.
