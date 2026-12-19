"""Repository del database di un singolo mercato (SQLite, senza dipendenze).

Un file SQLite contiene valutazioni (correnti e storico), annunci, occasioni,
stato delle ricerche e candidati scoperti. Modulo generico: gli identificatori
sono stringhe libere non vuote (nessun vincolo ISBN/EAN), il percorso del
database è fornito dal chiamante e le dataclass locali minimali accettano
payload originali in ``raw``.

Esclusi di proposito: import di formati legacy specifici di altri progetti.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence
from urllib.parse import quote as _url_quote

__all__ = [
    "BuybackQuote",
    "Database",
    "Listing",
    "MarketDatabase",
    "Opportunity",
    "SCHEMA",
    "SCHEMA_VERSION",
    "from_cents",
    "to_cents",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS valuations (
    identifier TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('offer', 'no_offer', 'error')),
    price_cents INTEGER,
    title TEXT,
    item_type TEXT,
    demand_rating INTEGER,
    warehouse_status INTEGER,
    description TEXT,
    currency TEXT NOT NULL DEFAULT 'EUR',
    checked_at TEXT NOT NULL,
    error TEXT
);

CREATE TABLE IF NOT EXISTS valuation_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier TEXT NOT NULL,
    provider TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('offer', 'no_offer', 'error')),
    price_cents INTEGER,
    title TEXT,
    item_type TEXT,
    demand_rating INTEGER,
    warehouse_status INTEGER,
    description TEXT,
    currency TEXT NOT NULL DEFAULT 'EUR',
    checked_at TEXT NOT NULL,
    error TEXT,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_valuation_history_identifier
    ON valuation_history (identifier, checked_at);

CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier TEXT NOT NULL,
    marketplace TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    shipping_cents INTEGER,
    currency TEXT NOT NULL DEFAULT 'EUR',
    query TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE (identifier, url)
);

CREATE INDEX IF NOT EXISTS idx_listings_identifier ON listings (identifier);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier TEXT NOT NULL,
    title TEXT,
    marketplace TEXT NOT NULL,
    url TEXT NOT NULL,
    buyback_cents INTEGER NOT NULL,
    buy_cents INTEGER NOT NULL,
    inbound_cents INTEGER NOT NULL DEFAULT 0,
    outbound_cents INTEGER NOT NULL DEFAULT 0,
    fee_cents INTEGER NOT NULL DEFAULT 0,
    packaging_cents INTEGER NOT NULL DEFAULT 0,
    gross_margin_cents INTEGER NOT NULL,
    net_margin_cents INTEGER NOT NULL,
    ratio TEXT,
    currency TEXT NOT NULL DEFAULT 'EUR',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (identifier, url)
);

CREATE TABLE IF NOT EXISTS harvest_candidates (
    identifier TEXT PRIMARY KEY,
    title TEXT,
    source TEXT NOT NULL,
    source_url TEXT,
    list_price_cents INTEGER,
    discovered_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    notes TEXT
);

CREATE TABLE IF NOT EXISTS search_state (
    identifier TEXT NOT NULL,
    marketplace TEXT NOT NULL,
    searched_at TEXT NOT NULL,
    PRIMARY KEY (identifier, marketplace)
);
"""

SCHEMA_VERSION = "1"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _utc_now().isoformat()


def _clean_identifier(value: object) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def to_cents(value: Decimal | int | float | str | None) -> int | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return int(amount * 100)


def from_cents(value: int | None) -> Decimal | None:
    return None if value is None else (Decimal(value) / 100).quantize(Decimal("0.01"))


@dataclass(frozen=True, kw_only=True)
class BuybackQuote:
    """Quotazione di riacquisto minimale; il payload originale vive in ``raw``."""

    identifier: str
    provider: str = ""
    price: Decimal | None = None
    title: str | None = None
    item_type: str | None = None
    demand_rating: int | None = None
    warehouse_status: int | None = None
    description: str | None = None
    currency: str = "EUR"
    checked_at: datetime = field(default_factory=_utc_now)
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        return "offer" if self.price is not None else "no_offer"

    @property
    def available(self) -> bool:
        return self.status == "offer"


@dataclass(frozen=True, kw_only=True)
class Listing:
    """Annuncio normalizzato minimale; il payload originale vive in ``raw``."""

    title: str
    url: str
    price: Decimal
    identifier: str
    marketplace: str
    currency: str = "EUR"
    shipping_cost: Decimal | None = None
    query: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        if not str(self.title).strip():
            raise ValueError("title non può essere vuoto")
        if not str(self.url).startswith(("http://", "https://")):
            raise ValueError("L'URL dell'annuncio deve essere assoluto")
        if not isinstance(self.price, Decimal) or self.price < 0:
            raise ValueError("price deve essere un Decimal non negativo")
        if len(str(self.currency)) != 3:
            raise ValueError("La valuta deve avere 3 lettere")


@dataclass(frozen=True, kw_only=True)
class Opportunity:
    """Occasione calcolata da un annuncio; il payload originale vive in ``raw``."""

    identifier: str
    title: str = ""
    marketplace: str = ""
    url: str = ""
    buy_price: Decimal = Decimal("0")
    buyback_price: Decimal = Decimal("0")
    inbound_shipping: Decimal = Decimal("0")
    outbound_shipping: Decimal = Decimal("0")
    platform_fee: Decimal = Decimal("0")
    packaging: Decimal = Decimal("0")
    currency: str = "EUR"
    created_at: datetime = field(default_factory=_utc_now)
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def total_cost(self) -> Decimal:
        return (
            self.buy_price
            + self.inbound_shipping
            + self.outbound_shipping
            + self.platform_fee
            + self.packaging
        )

    @property
    def gross_margin(self) -> Decimal:
        return self.buyback_price - self.buy_price

    @property
    def net_margin(self) -> Decimal:
        return self.buyback_price - self.total_cost

    @property
    def ratio(self) -> Decimal | None:
        if self.buyback_price <= 0:
            return None
        return (self.buy_price / self.buyback_price).quantize(Decimal("0.01"))


class Database:
    """Wrapper SQLite locale con WAL, transazioni e modalità sola lettura."""

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self.path = Path(path)
        self.read_only = read_only
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        if self.read_only:
            uri = f"file:{_url_quote(str(self.path.resolve()))}?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=30)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA query_only = ON")
            return connection
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if self.read_only:
            raise RuntimeError("Database aperto in sola lettura: scrittura non consentita")
        connection = self.connect()
        try:
            connection.execute("BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return list(connection.execute(sql, params).fetchall())

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(sql, params).fetchone()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(sql, params)
            return int(cursor.lastrowid or 0)

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.query_one(sql, params)
        return None if row is None else row[0]

    def table_exists(self, name: str) -> bool:
        row = self.query_one(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        )
        return row is not None


class MarketDatabase:
    """Repository di un singolo mercato: valutazioni, annunci, occasioni, stato."""

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self.db = Database(path, read_only=read_only)

    @property
    def path(self) -> Path:
        return self.db.path

    def initialize(self) -> "MarketDatabase":
        with self.db.transaction() as connection:
            connection.executescript(SCHEMA)
            connection.execute(
                "INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('version', ?)",
                (SCHEMA_VERSION,),
            )
        return self

    def upsert_valuation(
        self,
        quote: BuybackQuote,
        *,
        fallback_title: str | None = None,
        checked_at: datetime | None = None,
    ) -> None:
        with self.db.transaction() as connection:
            self._write_valuation(
                connection,
                quote,
                fallback_title=fallback_title,
                checked_at=checked_at,
            )

    @staticmethod
    def _write_valuation(
        connection: Any,
        quote: BuybackQuote,
        *,
        fallback_title: str | None = None,
        checked_at: datetime | None = None,
    ) -> None:
        timestamp = (checked_at or quote.checked_at).astimezone(timezone.utc).isoformat()
        values = (
            quote.identifier,
            quote.provider,
            quote.status,
            to_cents(quote.price),
            quote.title or fallback_title,
            quote.item_type,
            quote.demand_rating,
            quote.warehouse_status,
            quote.description,
            quote.currency,
            timestamp,
            quote.error,
        )
        connection.execute(
            """
            INSERT INTO valuations (
                identifier, provider, status, price_cents, title, item_type,
                demand_rating, warehouse_status, description, currency,
                checked_at, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(identifier) DO UPDATE SET
                provider = excluded.provider,
                status = excluded.status,
                price_cents = excluded.price_cents,
                title = excluded.title,
                item_type = excluded.item_type,
                demand_rating = excluded.demand_rating,
                warehouse_status = excluded.warehouse_status,
                description = excluded.description,
                currency = excluded.currency,
                checked_at = excluded.checked_at,
                error = excluded.error
            """,
            values,
        )
        connection.execute(
            """
            INSERT INTO valuation_history (
                identifier, provider, status, price_cents, title, item_type,
                demand_rating, warehouse_status, description, currency,
                checked_at, error, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*values, _now()),
        )

    def get_valuation(self, identifier: str) -> BuybackQuote | None:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            return None
        row = self.db.query_one(
            "SELECT * FROM valuations WHERE identifier = ?", (normalized,)
        )
        if row is None:
            return None
        return self._quote_from_row(row)

    def get_valuation_record(self, identifier: str) -> dict[str, Any] | None:
        quote = self.get_valuation(identifier)
        if quote is None:
            return None
        return {
            "identifier": quote.identifier,
            "status": quote.status,
            "price": str(quote.price) if quote.price is not None else None,
            "title": quote.title,
            "item_type": quote.item_type,
            "demand_rating": quote.demand_rating,
            "warehouse_status": quote.warehouse_status,
            "description": quote.description,
            "currency": quote.currency,
            "checked_at": quote.checked_at.isoformat(),
            "error": quote.error,
        }

    def valuation_records(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM valuations ORDER BY identifier")
        return [self._record_from_row(row) for row in rows]

    def save_listing(
        self, identifier: str, listing: Listing, *, query: str | None = None
    ) -> int:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        with self.db.transaction() as connection:
            return self._write_listing(connection, normalized, listing, query=query)

    @staticmethod
    def _write_listing(
        connection: Any,
        normalized: str,
        listing: Any,
        *,
        query: str | None = None,
    ) -> int:
        now = _now()
        connection.execute(
            """
            INSERT INTO listings (
                identifier, marketplace, title, url, price_cents, shipping_cents,
                currency, query, first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(identifier, url) DO UPDATE SET
                marketplace = excluded.marketplace,
                title = excluded.title,
                price_cents = excluded.price_cents,
                shipping_cents = excluded.shipping_cents,
                currency = excluded.currency,
                query = excluded.query,
                last_seen_at = excluded.last_seen_at
            """,
            (
                normalized,
                listing.marketplace,
                listing.title,
                listing.url,
                to_cents(listing.price),
                to_cents(listing.shipping_cost),
                listing.currency,
                query or normalized,
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT id FROM listings WHERE identifier = ? AND url = ?",
            (normalized, listing.url),
        ).fetchone()
        return int(row["id"])

    def save_listings(
        self, identifier: str, listings: Iterable[Any], *, query: str | None = None
    ) -> int:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        count = 0
        with self.db.transaction() as connection:
            for listing in listings:
                self._write_listing(connection, normalized, listing, query=query)
                count += 1
        return count

    def listings_for(self, identifier: str) -> list[Listing]:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            return []
        rows = self.db.query(
            "SELECT * FROM listings WHERE identifier = ? ORDER BY price_cents, marketplace",
            (normalized,),
        )
        return [self._listing_from_row(row) for row in rows]

    def listing_records(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM listings ORDER BY identifier, price_cents")
        return [
            {
                "identifier": row["identifier"],
                "title": row["title"],
                "url": row["url"],
                "price": str(from_cents(row["price_cents"])),
                "currency": row["currency"],
                "shipping_cost": (
                    str(from_cents(row["shipping_cents"]))
                    if row["shipping_cents"] is not None
                    else None
                ),
                "marketplace": row["marketplace"],
                "query": row["query"],
                "first_seen_at": row["first_seen_at"],
                "last_seen_at": row["last_seen_at"],
            }
            for row in rows
        ]

    def add_opportunity(self, opportunity: Opportunity) -> int:
        with self.db.transaction() as connection:
            return self._write_opportunity(connection, opportunity)

    def replace_opportunities(
        self, identifier: str, opportunities: Iterable[Opportunity]
    ) -> int:
        """Sostituisce le occasioni di un identificatore in una sola transazione."""
        normalized = _clean_identifier(identifier)
        if normalized is None:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        count = 0
        with self.db.transaction() as connection:
            connection.execute(
                "DELETE FROM opportunities WHERE identifier = ?", (normalized,)
            )
            for opportunity in opportunities:
                self._write_opportunity(connection, opportunity)
                count += 1
        return count

    @staticmethod
    def _write_opportunity(connection: Any, opportunity: Opportunity) -> int:
        now = _now()
        connection.execute(
            """
            INSERT INTO opportunities (
                identifier, title, marketplace, url, buyback_cents, buy_cents,
                inbound_cents, outbound_cents, fee_cents, packaging_cents,
                gross_margin_cents, net_margin_cents, ratio, currency,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(identifier, url) DO UPDATE SET
                title = excluded.title,
                marketplace = excluded.marketplace,
                buyback_cents = excluded.buyback_cents,
                buy_cents = excluded.buy_cents,
                inbound_cents = excluded.inbound_cents,
                outbound_cents = excluded.outbound_cents,
                fee_cents = excluded.fee_cents,
                packaging_cents = excluded.packaging_cents,
                gross_margin_cents = excluded.gross_margin_cents,
                net_margin_cents = excluded.net_margin_cents,
                ratio = excluded.ratio,
                currency = excluded.currency,
                updated_at = excluded.updated_at
            """,
            (
                opportunity.identifier,
                opportunity.title,
                opportunity.marketplace,
                opportunity.url,
                to_cents(opportunity.buyback_price),
                to_cents(opportunity.buy_price),
                to_cents(opportunity.inbound_shipping),
                to_cents(opportunity.outbound_shipping),
                to_cents(opportunity.platform_fee),
                to_cents(opportunity.packaging),
                to_cents(opportunity.gross_margin),
                to_cents(opportunity.net_margin),
                str(opportunity.ratio) if opportunity.ratio is not None else None,
                opportunity.currency,
                opportunity.created_at.isoformat(),
                now,
            ),
        )
        row = connection.execute(
            "SELECT id FROM opportunities WHERE identifier = ? AND url = ?",
            (opportunity.identifier, opportunity.url),
        ).fetchone()
        return int(row["id"])

    def mark_searched(self, identifier: str, marketplace: str) -> None:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        with self.db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO search_state (identifier, marketplace, searched_at)
                VALUES (?, ?, ?)
                ON CONFLICT(identifier, marketplace) DO UPDATE SET
                    searched_at = excluded.searched_at
                """,
                (normalized, marketplace, _now()),
            )

    def searched_marketplaces(self, identifier: str) -> set[str]:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            return set()
        rows = self.db.query(
            "SELECT marketplace FROM search_state WHERE identifier = ?", (normalized,)
        )
        return {str(row["marketplace"]) for row in rows}

    def clear_search_state(self, identifier: str | None = None) -> None:
        with self.db.transaction() as connection:
            if identifier is None:
                connection.execute("DELETE FROM search_state")
            else:
                normalized = _clean_identifier(identifier)
                if normalized is None:
                    raise ValueError(f"Identificatore non valido: {identifier!r}")
                connection.execute(
                    "DELETE FROM search_state WHERE identifier = ?", (normalized,)
                )

    def opportunity_records(self) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM opportunities ORDER BY net_margin_cents DESC, identifier"
        )
        return [self._opportunity_from_row(row) for row in rows]

    @staticmethod
    def _opportunity_from_row(row: Any) -> dict[str, Any]:
        return {
            "identifier": row["identifier"],
            "title": row["title"],
            "marketplace": row["marketplace"],
            "url": row["url"],
            "buyback_price": str(from_cents(row["buyback_cents"])),
            "buy_price": str(from_cents(row["buy_cents"])),
            "inbound_shipping": str(from_cents(row["inbound_cents"])),
            "outbound_shipping": str(from_cents(row["outbound_cents"])),
            "platform_fee": str(from_cents(row["fee_cents"])),
            "packaging": str(from_cents(row["packaging_cents"])),
            "gross_margin": str(from_cents(row["gross_margin_cents"])),
            "net_margin": str(from_cents(row["net_margin_cents"])),
            "ratio": row["ratio"],
            "currency": row["currency"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def activity(self) -> dict[str, Any]:
        """Fotografia: freschezza, distribuzione per marketplace e migliore occasione."""
        last_valuation = self.db.scalar("SELECT MAX(checked_at) FROM valuations")
        last_listing = self.db.scalar("SELECT MAX(last_seen_at) FROM listings")
        last_opportunity = self.db.scalar("SELECT MAX(updated_at) FROM opportunities")
        listings = {
            str(row["marketplace"]): int(row["count"])
            for row in self.db.query(
                """
                SELECT marketplace, COUNT(*) AS count
                FROM listings GROUP BY marketplace ORDER BY count DESC, marketplace
                """
            )
        }
        opportunities = {
            str(row["marketplace"]): int(row["count"])
            for row in self.db.query(
                """
                SELECT marketplace, COUNT(*) AS count
                FROM opportunities GROUP BY marketplace ORDER BY count DESC, marketplace
                """
            )
        }
        top_row = self.db.query_one(
            "SELECT * FROM opportunities ORDER BY net_margin_cents DESC, identifier LIMIT 1"
        )
        return {
            "last_valuation_at": last_valuation,
            "last_listing_at": last_listing,
            "last_opportunity_at": last_opportunity,
            "listings_by_marketplace": listings,
            "opportunities_by_marketplace": opportunities,
            "top_opportunity": (
                None if top_row is None else self._opportunity_from_row(top_row)
            ),
        }

    def save_harvest_candidate(
        self,
        identifier: str,
        *,
        title: str = "",
        source: str = "manual",
        source_url: str | None = None,
        list_price: Decimal | None = None,
        status: str = "new",
        notes: str = "",
    ) -> None:
        normalized = _clean_identifier(identifier)
        if normalized is None:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        with self.db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO harvest_candidates (
                    identifier, title, source, source_url, list_price_cents,
                    discovered_at, status, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(identifier) DO UPDATE SET
                    title = CASE WHEN excluded.title <> '' THEN excluded.title ELSE harvest_candidates.title END,
                    source = excluded.source,
                    source_url = COALESCE(excluded.source_url, harvest_candidates.source_url),
                    list_price_cents = COALESCE(excluded.list_price_cents, harvest_candidates.list_price_cents),
                    status = excluded.status,
                    notes = excluded.notes
                """,
                (
                    normalized,
                    title,
                    source,
                    source_url,
                    to_cents(list_price),
                    _now(),
                    status,
                    notes,
                ),
            )

    def harvest_candidates(self) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM harvest_candidates ORDER BY discovered_at DESC"
        )
        return [dict(row) for row in rows]

    def summary(self) -> dict[str, Any]:
        statuses = {
            row["status"]: row["count"]
            for row in self.db.query(
                "SELECT status, COUNT(*) AS count FROM valuations GROUP BY status"
            )
        }
        types = {
            row["item_type"] or "unknown": row["count"]
            for row in self.db.query(
                "SELECT item_type, COUNT(*) AS count FROM valuations GROUP BY item_type"
            )
        }
        total_cents = self.db.scalar(
            "SELECT COALESCE(SUM(price_cents), 0) FROM valuations WHERE status = 'offer'"
        )
        return {
            "valuations": sum(statuses.values()),
            "by_status": statuses,
            "by_type": types,
            "offers_total": str(from_cents(int(total_cents or 0))),
            "listings": int(self.db.scalar("SELECT COUNT(*) FROM listings") or 0),
            "opportunities": int(
                self.db.scalar("SELECT COUNT(*) FROM opportunities") or 0
            ),
            "harvest_candidates": int(
                self.db.scalar("SELECT COUNT(*) FROM harvest_candidates") or 0
            ),
            "valuation_history": int(
                self.db.scalar("SELECT COUNT(*) FROM valuation_history") or 0
            ),
            "searched_identifiers": int(
                self.db.scalar("SELECT COUNT(DISTINCT identifier) FROM search_state")
                or 0
            ),
        }

    @staticmethod
    def _quote_from_row(row: Any) -> BuybackQuote:
        return BuybackQuote(
            provider=row["provider"],
            identifier=row["identifier"],
            price=from_cents(row["price_cents"]),
            title=row["title"],
            item_type=row["item_type"],
            demand_rating=row["demand_rating"],
            warehouse_status=row["warehouse_status"],
            description=row["description"],
            currency=row["currency"],
            checked_at=datetime.fromisoformat(row["checked_at"]),
            error=row["error"],
        )

    @staticmethod
    def _record_from_row(row: Any) -> dict[str, Any]:
        quote = MarketDatabase._quote_from_row(row)
        return {
            "identifier": quote.identifier,
            "status": quote.status,
            "price": str(quote.price) if quote.price is not None else None,
            "title": quote.title,
            "item_type": quote.item_type,
            "demand_rating": quote.demand_rating,
            "warehouse_status": quote.warehouse_status,
            "description": quote.description,
            "currency": quote.currency,
            "checked_at": quote.checked_at.isoformat(),
            "error": quote.error,
        }

    @staticmethod
    def _listing_from_row(row: Any) -> Listing:
        return Listing(
            title=row["title"],
            url=row["url"],
            price=from_cents(row["price_cents"]) or Decimal("0"),
            currency=row["currency"],
            identifier=row["identifier"],
            shipping_cost=from_cents(row["shipping_cents"]),
            marketplace=row["marketplace"],
            query=row["query"],
        )
