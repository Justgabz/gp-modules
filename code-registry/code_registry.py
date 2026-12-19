"""Registro trasversale di codici su SQLite, senza dipendenze esterne.

È l'indice unico di tutti i codici trovati da qualunque fonte (harvester, file,
cataloghi, valutazioni). Non contiene prezzi: quelli restano in altri database.
Lo stato di triage (``state``, ``next_review_at``) viene scritto solo dal modulo
triage e non viene mai sovrascritto dalle importazioni.

Modulo generico: il percorso del database è obbligatorio e la normalizzazione
dei codici e la classificazione del mercato sono callback iniettabili.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "CodeRegistry",
    "RegisterResult",
    "SCHEMA",
    "classify_market",
    "register_codes",
]

CodeNormalizer = Callable[[object], str | None]
MarketClassifier = Callable[[str, Iterable[str]], str]

SCHEMA = """
CREATE TABLE IF NOT EXISTS identifiers (
    identifier TEXT PRIMARY KEY,
    market TEXT NOT NULL,
    markets TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    sources TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'new',
    next_review_at TEXT,
    discarded_reason TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS code_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier TEXT NOT NULL REFERENCES identifiers(identifier),
    event TEXT NOT NULL,
    source TEXT NOT NULL,
    detail TEXT,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_files (
    path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    lines INTEGER NOT NULL,
    codes INTEGER NOT NULL,
    market TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_identifiers_state ON identifiers(state);
CREATE INDEX IF NOT EXISTS idx_identifiers_market ON identifiers(market);
CREATE INDEX IF NOT EXISTS idx_code_events_identifier ON code_events(identifier);
"""


def _default_normalize(value: object) -> str | None:
    cleaned = str(value or "").strip()
    return cleaned or None


def classify_market(code: str, markets: Iterable[str]) -> str:
    """Classificazione di default: primo mercato in ordine alfabetico.

    Il chiamante può passare un ``classify`` personalizzato al registro.
    """
    names = sorted({str(market) for market in markets if str(market).strip()})
    return names[0] if names else "unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class RegisterResult:
    source: str
    new: int = 0
    updated: int = 0
    invalid: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "new": self.new,
            "updated": self.updated,
            "invalid": self.invalid,
        }


class CodeRegistry:
    """Connessione al registro. Le scritture restano in transazione finché non si chiama ``commit``."""

    def __init__(
        self,
        path: str | Path,
        *,
        normalize: CodeNormalizer | None = None,
        classify: MarketClassifier | None = None,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._normalize_code = normalize or _default_normalize
        self._classify = classify or classify_market
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)

    def register(
        self,
        codes: Iterable[tuple[str, str]],
        *,
        market: str,
        source: str,
    ) -> RegisterResult:
        """Registra codici ``(identificatore, titolo)`` provenienti da ``source``.

        Nuovi codici: stato ``new`` ed evento ``discovered``. Codici già noti:
        si aggiornano provenienza, mercati, ``last_seen_at`` e titolo se mancava.
        Lo stato di triage non viene mai toccato.
        """
        result = RegisterResult(source=source)
        now = _now()
        for raw_identifier, title in codes:
            code = self._normalize_code(raw_identifier)
            if code is None:
                result.invalid += 1
                continue
            row = self.connection.execute(
                "SELECT markets, sources, title, market FROM identifiers WHERE identifier = ?",
                (code,),
            ).fetchone()
            clean_title = " ".join(str(title or "").split())
            if row is None:
                markets = {market}
                self.connection.execute(
                    """INSERT INTO identifiers
                       (identifier, market, markets, title, sources,
                        first_seen_at, last_seen_at, state)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'new')""",
                    (
                        code,
                        self._classify(code, markets),
                        ",".join(sorted(markets)),
                        clean_title,
                        source,
                        now,
                        now,
                    ),
                )
                self.connection.execute(
                    """INSERT INTO code_events (identifier, event, source, detail, recorded_at)
                       VALUES (?, 'discovered', ?, ?, ?)""",
                    (code, source, market, now),
                )
                result.new += 1
                continue

            markets = set(filter(None, row["markets"].split(","))) | {market}
            sources = set(filter(None, row["sources"].split(","))) | {source}
            current_market = row["market"]
            new_market = self._classify(code, markets)
            if current_market != "unknown" and current_market in markets:
                new_market = current_market
            self.connection.execute(
                """UPDATE identifiers
                   SET market = ?, markets = ?, sources = ?, last_seen_at = ?,
                       title = CASE WHEN title = '' THEN ? ELSE title END
                   WHERE identifier = ?""",
                (
                    new_market,
                    ",".join(sorted(markets)),
                    ",".join(sorted(sources))[:2000],
                    now,
                    clean_title,
                    code,
                ),
            )
            result.updated += 1
        return result

    def summary(self) -> dict[str, object]:
        states = {
            row["state"]: row["n"]
            for row in self.connection.execute(
                "SELECT state, COUNT(*) AS n FROM identifiers GROUP BY state"
            )
        }
        markets = {
            row["market"]: row["n"]
            for row in self.connection.execute(
                "SELECT market, COUNT(*) AS n FROM identifiers GROUP BY market"
            )
        }
        total = self.connection.execute("SELECT COUNT(*) FROM identifiers").fetchone()[0]
        return {
            "path": str(self.path),
            "identifiers": total,
            "states": states,
            "markets": markets,
        }

    def export(
        self,
        *,
        state: str | None = None,
        market: str | None = None,
    ) -> list[dict[str, object]]:
        """Codici filtrati per stato e/o mercato, ordinati per identificatore."""
        clauses: list[str] = []
        values: list[str] = []
        if state:
            clauses.append("state = ?")
            values.append(state)
        if market:
            clauses.append("market = ?")
            values.append(market)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.connection.execute(
            f"""SELECT identifier, market, markets, state, next_review_at, title,
                       sources, first_seen_at, last_seen_at, discarded_reason
                FROM identifiers {where} ORDER BY identifier""",
            values,
        )
        return [dict(row) for row in rows]

    def commit(self) -> None:
        self.connection.commit()

    def rollback(self) -> None:
        self.connection.rollback()

    def close(self) -> None:
        self.connection.close()


def register_codes(
    codes: Iterable[tuple[str, str]],
    *,
    market: str,
    source: str,
    path: str | Path,
    normalize: CodeNormalizer | None = None,
    classify: MarketClassifier | None = None,
) -> RegisterResult:
    """Scorciatoia: apre il registro, registra, salva subito e chiude."""
    registry = CodeRegistry(path, normalize=normalize, classify=classify)
    try:
        result = registry.register(codes, market=market, source=source)
        registry.commit()
        return result
    finally:
        registry.close()
