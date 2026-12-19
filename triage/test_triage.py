from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from triage import TriageSettings, decide, latest_valuations

SETTINGS = TriageSettings()


def _decide(price: float | None, status: str = "offer", minimum: float = 8.0):
    return decide(
        status=status,
        price_eur=price,
        min_buyback_price=minimum,
        checked_at=datetime.now(timezone.utc),
        settings=SETTINGS,
    )


def test_candidate_threshold_follows_min_buyback_price() -> None:
    assert _decide(7.0, minimum=6.5).state == "candidate"
    assert _decide(7.0, minimum=8.0).state == "watch"


def test_dormant_bands_with_threshold_eight() -> None:
    assert _decide(3.0).state == "watch"
    assert _decide(2.99).state == "dormant"
    assert _decide(0.50).state == "dormant"
    assert _decide(0.49).state == "dormant"
    assert _decide(0.49).review_after - datetime.now(timezone.utc) > timedelta(days=170)


def test_no_offer_and_error() -> None:
    assert _decide(None, status="no_offer").state == "no_offer"
    assert _decide(None, status="error").state == "error"


def test_default_settings_are_used_when_not_passed() -> None:
    decision = decide(
        status="offer",
        price_eur=10.0,
        min_buyback_price=8.0,
        checked_at=datetime.now(timezone.utc),
    )
    assert decision.state == "candidate"
    assert "offerta" in decision.reason


def test_latest_valuations_reads_valuation_table_in_read_only(tmp_path) -> None:
    path = tmp_path / "market.db"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE valuations (
                   identifier TEXT, status TEXT, price_cents INTEGER,
                   title TEXT, checked_at TEXT
               )"""
        )
        connection.execute(
            "INSERT INTO valuations VALUES (?, ?, ?, ?, ?)",
            ("X1", "offer", 1250, "Titolo", "2026-03-01T10:00:00+00:00"),
        )

    rows = latest_valuations(path)

    assert rows == [
        {
            "identifier": "X1",
            "status": "offer",
            "price_eur": 12.5,
            "title": "Titolo",
            "checked_at": datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc),
        }
    ]
    assert latest_valuations(tmp_path / "missing.db") == []
