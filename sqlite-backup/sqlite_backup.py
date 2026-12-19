"""Backup coerenti di database SQLite tramite l'API di SQLite.

Il backup usa ``Connection.backup`` invece di copiare i file: SQLite produce una
copia consistente anche in presenza di ``-wal`` e ``-shm``. Il file di
destinazione viene scritto in una posizione temporanea e poi spostato, così un
backup interrotto non lascia un database a metà.

Modulo generico: nessuna configurazione, solo percorsi di database.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Iterable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "BackupError",
    "backup_database",
    "backup_databases",
    "backup_overview",
]


class BackupError(RuntimeError):
    """Backup non eseguibile."""


def backup_database(source: str | Path, destination: str | Path) -> Path:
    """Copia ``source`` in ``destination`` leggendo uno snapshot consistente."""
    source_path = Path(source)
    destination_path = Path(destination)
    if not source_path.is_file():
        raise BackupError(f"Database non trovato: {source_path}")
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    if source_path.resolve() == destination_path.resolve():
        raise BackupError("Origine e destinazione del backup coincidono")

    fd, temporary = tempfile.mkstemp(
        dir=destination_path.parent,
        prefix=f".{destination_path.name}.",
        suffix=".tmp",
    )
    os.close(fd)
    try:
        with closing(sqlite3.connect(source_path, timeout=30)) as source_connection:
            with closing(sqlite3.connect(temporary)) as target_connection:
                source_connection.backup(target_connection)
        os.replace(temporary, destination_path)
    except sqlite3.Error as exc:
        raise BackupError(f"Backup di {source_path} non riuscito: {exc}") from exc
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return destination_path


def backup_databases(
    paths: Iterable[str | Path],
    destination_dir: str | Path,
    *,
    timestamp: datetime | None = None,
    names: dict[Path, str] | None = None,
) -> dict[str, Any]:
    """Backup di più database in una directory, con un unico timestamp.

    ``names`` mappa un percorso risolto (``Path.resolve()``) al nome del file
    di backup (default: ``stem`` del file sorgente). I database assenti vengono
    riportati con ``status = "missing"`` senza interrompere il backup.
    """
    moment = (timestamp or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = moment.strftime("%Y%m%dT%H%M%SZ")
    target = Path(destination_dir)
    target.mkdir(parents=True, exist_ok=True)

    items: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for raw_path in paths:
        source = Path(raw_path).resolve()
        if source in seen:
            continue
        seen.add(source)
        if not source.is_file():
            items.append(
                {
                    "source": str(source),
                    "status": "missing",
                    "reason": "il file non esiste",
                }
            )
            continue
        backup_name = (names or {}).get(source, source.stem)
        destination = target / f"{backup_name}-{stamp}.db"
        backup_database(source, destination)
        items.append(
            {
                "source": str(source),
                "destination": str(destination),
                "status": "created",
                "size_bytes": destination.stat().st_size,
            }
        )
    return {
        "timestamp": moment.isoformat(),
        "directory": str(target),
        "items": items,
        "created": sum(1 for item in items if item["status"] == "created"),
        "missing": sum(1 for item in items if item["status"] == "missing"),
    }


def backup_overview(directory: str | Path) -> dict[str, Any]:
    """Elenca i backup ``*.db`` presenti in ``directory`` senza crearne di nuovi."""
    target = Path(directory)
    items: list[dict[str, Any]] = []
    if target.is_dir():
        for path in target.glob("*.db"):
            if not path.is_file():
                continue
            stat = path.stat()
            items.append(
                {
                    "name": path.name,
                    "path": str(path),
                    "size_bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(
                        stat.st_mtime, timezone.utc
                    ).isoformat(),
                }
            )
    items.sort(key=lambda item: item["modified_at"], reverse=True)
    return {
        "directory": str(target),
        "exists": target.is_dir(),
        "count": len(items),
        "items": items,
        "latest": items[0] if items else None,
    }
