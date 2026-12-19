"""Stato dei codici e prossima revisione, calcolati dall'ultima valutazione.

Una sola funzione decide lo stato, così non esistono due logiche diverse. Le
soglie in euro derivano da un prezzo minimo di riacquisto, quindi cambiano con
i parametri del chiamante. Nessuna dipendenza esterna.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

__all__ = ["TriageDecision", "TriageSettings", "decide", "latest_valuations"]


@dataclass(frozen=True)
class TriageSettings:
    """Fasce di stato dei codici (stessi nomi e default storici)."""

    watch_ratio: float = 0.375
    dormant_ratio: float = 0.0625
    review_days_candidate: int = 14
    review_days_watch: int = 30
    review_days_dormant_mid: int = 90
    review_days_dormant_low: int = 180
    review_days_no_offer: int = 120
    review_days_error: int = 1


@dataclass(frozen=True)
class TriageDecision:
    state: str
    review_after: datetime
    reason: str


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def decide(
    *,
    status: str,
    price_eur: float | None,
    min_buyback_price: float,
    checked_at: datetime,
    settings: TriageSettings | None = None,
) -> TriageDecision:
    settings = settings or TriageSettings()

    def after(days: int) -> datetime:
        return checked_at + timedelta(days=days)

    if status == "error":
        return TriageDecision("error", after(settings.review_days_error), "errore provider")
    if status == "no_offer" or price_eur is None:
        return TriageDecision(
            "no_offer", after(settings.review_days_no_offer), "nessuna offerta"
        )

    threshold = min_buyback_price
    if price_eur >= threshold:
        return TriageDecision(
            "candidate",
            after(settings.review_days_candidate),
            f"offerta {price_eur:.2f} >= soglia {threshold:.2f}",
        )
    if price_eur >= threshold * settings.watch_ratio:
        return TriageDecision(
            "watch",
            after(settings.review_days_watch),
            f"offerta {price_eur:.2f} sopra {threshold * settings.watch_ratio:.2f}",
        )
    if price_eur >= threshold * settings.dormant_ratio:
        return TriageDecision(
            "dormant",
            after(settings.review_days_dormant_mid),
            f"offerta {price_eur:.2f} sopra {threshold * settings.dormant_ratio:.2f}",
        )
    return TriageDecision(
        "dormant",
        after(settings.review_days_dormant_low),
        f"offerta {price_eur:.2f} sotto {threshold * settings.dormant_ratio:.2f}",
    )


def latest_valuations(database: str | Path) -> list[dict]:
    """Ultima valutazione per identificatore da una tabella ``valuations``.

    Legge il database SQLite in sola lettura senza modificarlo. Restituisce ``[]``
    se il file non esiste. La tabella attesa ha colonne
    ``identifier, status, price_cents, title, checked_at``.
    """
    path = Path(database)
    if not path.is_file():
        return []
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT identifier, status, price_cents, title, checked_at FROM valuations"
        ).fetchall()
    finally:
        connection.close()
    return [
        {
            "identifier": row["identifier"],
            "status": row["status"],
            "price_eur": None
            if row["price_cents"] is None
            else row["price_cents"] / 100,
            "title": row["title"] or "",
            "checked_at": _parse(row["checked_at"]),
        }
        for row in rows
    ]
