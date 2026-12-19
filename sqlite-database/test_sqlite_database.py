from __future__ import annotations

import pytest

from sqlite_database import Database


def test_transaction_and_queries(tmp_path):
    db = Database(tmp_path / "sub" / "data.db")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (name) VALUES (?)", ("a",))

    assert db.table_exists("items")
    assert db.scalar("SELECT COUNT(*) FROM items") == 1
    row = db.query_one("SELECT name FROM items")
    assert row is not None and row["name"] == "a"

    new_id = db.execute("INSERT INTO items (name) VALUES (?)", ("b",))
    assert new_id == 2
    assert [row["name"] for row in db.query("SELECT name FROM items ORDER BY id")] == [
        "a",
        "b",
    ]


def test_transaction_rolls_back_on_error(tmp_path):
    db = Database(tmp_path / "data.db")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")

    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO t (x) VALUES (1)")
            raise RuntimeError("boom")

    assert db.scalar("SELECT COUNT(*) FROM t") == 0


def test_read_only_rejects_writes(tmp_path):
    path = tmp_path / "ro.db"
    Database(path).execute("CREATE TABLE t (x INTEGER)")

    read_only = Database(path, read_only=True)

    assert read_only.table_exists("t")
    assert read_only.scalar("SELECT COUNT(*) FROM t") == 0
    with pytest.raises(RuntimeError):
        read_only.execute("INSERT INTO t (x) VALUES (1)")
