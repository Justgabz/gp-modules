from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sqlite_backup import (
    BackupError,
    backup_database,
    backup_databases,
    backup_overview,
)


def _seed_database(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO items (name) VALUES ('a')")
    return path


def test_backup_database_copies_a_consistent_snapshot(tmp_path):
    source = _seed_database(tmp_path / "source.db")
    destination = tmp_path / "copies" / "source.db"

    result = backup_database(source, destination)

    assert result == destination
    assert destination.is_file()
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1


def test_backup_database_rejects_missing_source_and_same_path(tmp_path):
    missing = tmp_path / "missing.db"
    with pytest.raises(BackupError, match="non trovato"):
        backup_database(missing, tmp_path / "copy.db")

    existing = tmp_path / "existing.db"
    existing.write_bytes(b"")
    with pytest.raises(BackupError, match="coincidono"):
        backup_database(existing, existing)


def test_backup_databases_creates_one_file_per_existing_database(tmp_path):
    books = _seed_database(tmp_path / "markets" / "books.db")
    business = _seed_database(tmp_path / "business.db")
    missing = tmp_path / "missing.db"
    target = tmp_path / "backups"
    moment = datetime(2026, 3, 1, 12, 30, tzinfo=timezone.utc)

    result = backup_databases(
        [books, business, missing, books],
        target,
        timestamp=moment,
        names={business.resolve(): "business"},
    )

    assert result["created"] == 2
    assert result["missing"] == 1
    names = {
        Path(item["destination"]).name
        for item in result["items"]
        if item["status"] == "created"
    }
    assert names == {"books-20260301T123000Z.db", "business-20260301T123000Z.db"}
    assert all(
        Path(item["destination"]).is_file()
        for item in result["items"]
        if item["status"] == "created"
    )

    overview = backup_overview(target)
    assert overview["count"] == 2
    assert overview["latest"]["name"].endswith("Z.db")
    assert backup_overview(tmp_path / "absent")["exists"] is False
