from __future__ import annotations

from code_registry import CodeRegistry, register_codes

ISBN = "9788821457142"
EAN = "5053083264925"


def _registry(tmp_path) -> CodeRegistry:
    return CodeRegistry(tmp_path / "codes.db")


def _digits13(value: object) -> str | None:
    cleaned = str(value or "").strip()
    return cleaned if cleaned.isdigit() and len(cleaned) == 13 else None


def test_new_code_enters_with_state_new_and_event(tmp_path) -> None:
    registry = _registry(tmp_path)
    result = registry.register([(ISBN, "Libro  di   prova")], market="books", source="test")
    registry.commit()

    assert (result.new, result.updated, result.invalid) == (1, 0, 0)
    row = registry.connection.execute("SELECT * FROM identifiers").fetchone()
    assert row["state"] == "new"
    assert row["market"] == "books"
    assert row["title"] == "Libro di prova"
    events = registry.connection.execute("SELECT event FROM code_events").fetchall()
    assert [event["event"] for event in events] == ["discovered"]
    registry.close()


def test_known_code_is_updated_without_touching_state(tmp_path) -> None:
    registry = _registry(tmp_path)
    registry.register([(ISBN, "")], market="books", source="file:a")
    registry.connection.execute("UPDATE identifiers SET state = 'dormant'")
    registry.commit()

    result = registry.register([(ISBN, "Titolo nuovo")], market="books", source="harvest:vinted")
    registry.commit()

    assert (result.new, result.updated) == (0, 1)
    row = registry.connection.execute("SELECT * FROM identifiers").fetchone()
    assert row["state"] == "dormant"
    assert row["title"] == "Titolo nuovo"
    assert set(row["sources"].split(",")) == {"file:a", "harvest:vinted"}
    assert registry.connection.execute("SELECT COUNT(*) FROM code_events").fetchone()[0] == 1
    registry.close()


def test_injected_normalizer_counts_invalid_codes(tmp_path) -> None:
    registry = CodeRegistry(tmp_path / "codes.db", normalize=_digits13)
    result = registry.register([("123", ""), ("abc", ""), (EAN, "")], market="games", source="t")
    registry.commit()

    assert (result.new, result.invalid) == (1, 2)
    registry.close()


def test_market_is_stored_and_custom_classifier_is_used(tmp_path) -> None:
    registry = _registry(tmp_path)
    registry.register([(EAN, "")], market="dvd", source="t")
    registry.commit()
    market = registry.connection.execute("SELECT market FROM identifiers").fetchone()[0]
    assert market == "dvd"
    registry.close()

    custom = CodeRegistry(
        tmp_path / "custom.db",
        classify=lambda code, markets: "custom",
    )
    custom.register([(EAN, "")], market="dvd", source="t")
    custom.commit()
    row = custom.connection.execute("SELECT market FROM identifiers").fetchone()
    assert row["market"] == "custom"
    custom.close()


def test_register_codes_saves_immediately(tmp_path) -> None:
    path = tmp_path / "codes.db"
    result = register_codes([(ISBN, "x")], market="books", source="test", path=path)
    assert result.new == 1
    registry = CodeRegistry(path)
    assert registry.summary()["identifiers"] == 1
    registry.close()
