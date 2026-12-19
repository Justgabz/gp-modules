"""Registro economico e calcoli di redditività, senza dipendenze esterne.

Contiene i modelli minimi (``Purchase``, ``Sale``, ``Expense``), i calcoli puri
(incasso lordo/netto, costo del venduto, margine, utile netto, ROI) e il
repository SQLite del registro (``BusinessDatabase``).

Definizioni usate:

- incasso lordo: prezzo di vendita + spedizione addebitata all'acquirente;
- incasso netto: incasso lordo - commissioni - spedizione pagata - altre spese;
- costo del venduto (COGS): quota del costo d'acquisto attribuita alla vendita;
- margine commerciale: incasso netto - COGS;
- utile netto: margine commerciale - spese operative;
- ROI: utile netto / (COGS + spese operative).

Modulo generico: ``market`` è un'etichetta libera (default ``""``) e gli
identificatori sono stringhe opzionali senza vincoli di formato.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from urllib.parse import quote as _url_quote

__all__ = [
    "BusinessDatabase",
    "BusinessReport",
    "CENT",
    "Database",
    "Expense",
    "Purchase",
    "SCHEMA",
    "SCHEMA_VERSION",
    "Sale",
    "SaleEconomics",
    "ZERO",
    "allocate_cost",
    "build_report",
    "calculate_sale",
    "from_cents",
    "money",
    "report_to_dict",
    "safe_ratio",
    "to_cents",
]

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _utc_now().isoformat()


def money(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def safe_ratio(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    if denominator == 0:
        return None
    return (numerator / denominator).quantize(Decimal("0.0001"))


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


def _optional_date(value: str) -> date:
    return date.fromisoformat(value)


def _clean_optional(value: object) -> str | None:
    if value in (None, ""):
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _coerce_amount(name: str, value: Any) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{name} non è un importo valido: {value!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{name} deve essere >= 0")
    return amount


@dataclass(frozen=True, kw_only=True)
class Purchase:
    purchased_on: date
    unit_cost: Decimal
    market: str = ""
    title: str = ""
    identifier: str | None = None
    marketplace: str = ""
    quantity: int = 1
    shipping_cost: Decimal = Decimal("0")
    other_cost: Decimal = Decimal("0")
    condition: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if self.quantity < 1:
            raise ValueError("quantity deve essere almeno 1")
        object.__setattr__(self, "identifier", _clean_optional(self.identifier))
        for name in ("unit_cost", "shipping_cost", "other_cost"):
            object.__setattr__(self, name, _coerce_amount(name, getattr(self, name)))

    @property
    def total_cost(self) -> Decimal:
        return (self.unit_cost * self.quantity) + self.shipping_cost + self.other_cost

    @property
    def unit_landed_cost(self) -> Decimal:
        return self.total_cost / self.quantity


@dataclass(frozen=True, kw_only=True)
class Sale:
    sold_on: date
    gross_amount: Decimal
    market: str = ""
    title: str = ""
    identifier: str | None = None
    channel: str = ""
    quantity: int = 1
    shipping_charged: Decimal = Decimal("0")
    marketplace_fees: Decimal = Decimal("0")
    shipping_cost: Decimal = Decimal("0")
    other_cost: Decimal = Decimal("0")
    cost_basis: Decimal | None = None
    purchase_id: int | None = None
    status: str = "paid"
    notes: str = ""

    def __post_init__(self) -> None:
        if self.quantity < 1:
            raise ValueError("quantity deve essere almeno 1")
        if self.status not in ("pending", "paid", "cancelled"):
            raise ValueError("status deve essere pending, paid o cancelled")
        if self.cost_basis is not None and self.purchase_id is not None:
            raise ValueError("Indica purchase_id oppure cost_basis, non entrambi")
        if self.purchase_id is not None and self.purchase_id < 1:
            raise ValueError("purchase_id deve essere almeno 1")
        object.__setattr__(self, "identifier", _clean_optional(self.identifier))
        for name in (
            "gross_amount",
            "shipping_charged",
            "marketplace_fees",
            "shipping_cost",
            "other_cost",
        ):
            object.__setattr__(self, name, _coerce_amount(name, getattr(self, name)))
        if self.cost_basis is not None:
            object.__setattr__(
                self, "cost_basis", _coerce_amount("cost_basis", self.cost_basis)
            )

    @property
    def gross_receipts(self) -> Decimal:
        return self.gross_amount + self.shipping_charged

    @property
    def sale_costs(self) -> Decimal:
        return self.marketplace_fees + self.shipping_cost + self.other_cost

    @property
    def net_receipts(self) -> Decimal:
        return self.gross_receipts - self.sale_costs


@dataclass(frozen=True, kw_only=True)
class Expense:
    spent_on: date
    amount: Decimal
    market: str | None = None
    category: str = "generale"
    description: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", _coerce_amount("amount", self.amount))
        if self.market in (None, ""):
            object.__setattr__(self, "market", None)
        else:
            object.__setattr__(self, "market", str(self.market).strip().lower())


def allocate_cost(purchase: Purchase, sale_quantity: int) -> Decimal:
    """Attribuisce al venduto la quota di costo sbarcato dell'acquisto."""
    if sale_quantity < 1:
        raise ValueError("La quantità venduta deve essere almeno 1")
    if sale_quantity > purchase.quantity:
        raise ValueError("La quantità venduta supera quella acquistata")
    return money(purchase.unit_landed_cost * sale_quantity)


@dataclass(frozen=True)
class SaleEconomics:
    sale_id: int | None
    market: str
    gross_receipts: Decimal
    net_receipts: Decimal
    cost_of_goods: Decimal
    profit: Decimal
    cost_known: bool
    status: str

    @property
    def margin_percent(self) -> Decimal | None:
        return safe_ratio(self.profit, self.net_receipts)


@dataclass
class BusinessReport:
    sales_count: int = 0
    cancelled_sales: int = 0
    uncosted_sales: int = 0
    gross_receipts: Decimal = ZERO
    net_receipts: Decimal = ZERO
    pending_receipts: Decimal = ZERO
    cost_of_goods: Decimal = ZERO
    margin: Decimal = ZERO
    operating_expenses: Decimal = ZERO
    net_profit: Decimal = ZERO
    known_profit: Decimal = ZERO
    roi: Decimal | None = None
    by_market: dict[str, dict[str, Decimal | int]] = field(default_factory=dict)
    by_channel: dict[str, dict[str, Decimal | int]] = field(default_factory=dict)

    @property
    def margin_percent(self) -> Decimal | None:
        return safe_ratio(self.margin, self.net_receipts)


def calculate_sale(
    sale: Sale,
    *,
    purchase: Purchase | None = None,
    sale_id: int | None = None,
) -> SaleEconomics:
    if sale.purchase_id is not None and purchase is None:
        raise ValueError(f"Acquisto {sale.purchase_id} non trovato per la vendita")
    if purchase is not None and purchase.market != sale.market:
        raise ValueError("Acquisto e vendita appartengono a mercati diversi")
    cost_known = purchase is not None or sale.cost_basis is not None
    if purchase is not None:
        cost = allocate_cost(purchase, sale.quantity)
    elif sale.cost_basis is not None:
        cost = money(sale.cost_basis)
    else:
        cost = ZERO
    net = money(sale.net_receipts)
    profit = money(net - cost)
    return SaleEconomics(
        sale_id=sale_id,
        market=sale.market,
        gross_receipts=money(sale.gross_receipts),
        net_receipts=net,
        cost_of_goods=cost,
        profit=profit if cost_known else ZERO,
        cost_known=cost_known,
        status=sale.status,
    )


def build_report(
    sales: Iterable[tuple[int | None, Sale, Purchase | None]],
    expenses: Iterable[Expense] = (),
) -> BusinessReport:
    report = BusinessReport()
    for sale_id, sale, purchase in sales:
        if sale.status == "cancelled":
            report.cancelled_sales += 1
            continue
        economics = calculate_sale(sale, purchase=purchase, sale_id=sale_id)
        report.sales_count += 1
        report.gross_receipts += economics.gross_receipts
        report.net_receipts += economics.net_receipts
        report.cost_of_goods += economics.cost_of_goods
        report.margin += economics.net_receipts - economics.cost_of_goods
        if sale.status == "pending":
            report.pending_receipts += economics.net_receipts
        if economics.cost_known:
            report.known_profit += economics.profit
        else:
            report.uncosted_sales += 1

        market = report.by_market.setdefault(
            sale.market,
            {
                "sales": 0,
                "gross_receipts": ZERO,
                "net_receipts": ZERO,
                "cost_of_goods": ZERO,
                "margin": ZERO,
                "profit": ZERO,
            },
        )
        market["sales"] = int(market["sales"]) + 1
        for key, value in (
            ("gross_receipts", economics.gross_receipts),
            ("net_receipts", economics.net_receipts),
            ("cost_of_goods", economics.cost_of_goods),
            ("margin", economics.net_receipts - economics.cost_of_goods),
            ("profit", economics.profit if economics.cost_known else ZERO),
        ):
            market[key] = money(Decimal(market[key]) + value)  # type: ignore[arg-type]

        channel_key = sale.channel or "(non indicato)"
        channel = report.by_channel.setdefault(
            channel_key,
            {"sales": 0, "net_receipts": ZERO, "profit": ZERO},
        )
        channel["sales"] = int(channel["sales"]) + 1
        channel["net_receipts"] = money(
            Decimal(channel["net_receipts"]) + economics.net_receipts
        )
        channel["profit"] = money(
            Decimal(channel["profit"])
            + (economics.profit if economics.cost_known else ZERO)
        )

    for expense in expenses:
        report.operating_expenses += money(expense.amount)
    report.net_profit = money(report.margin - report.operating_expenses)
    invested = report.cost_of_goods + report.operating_expenses
    report.roi = safe_ratio(report.net_profit, invested)
    for values in report.by_market.values():
        for key in ("gross_receipts", "net_receipts", "cost_of_goods", "margin", "profit"):
            values[key] = money(Decimal(values[key]))
    for values in report.by_channel.values():
        for key in ("net_receipts", "profit"):
            values[key] = money(Decimal(values[key]))
    return report


def report_to_dict(report: BusinessReport) -> dict[str, object]:
    def text(value: Decimal | None) -> str | None:
        return None if value is None else f"{money(value):.2f}"

    def rate(value: Decimal | None) -> str | None:
        return None if value is None else f"{value.quantize(Decimal('0.0001'))}"

    return {
        "sales_count": report.sales_count,
        "cancelled_sales": report.cancelled_sales,
        "uncosted_sales": report.uncosted_sales,
        "gross_receipts": text(report.gross_receipts),
        "net_receipts": text(report.net_receipts),
        "pending_receipts": text(report.pending_receipts),
        "cost_of_goods": text(report.cost_of_goods),
        "margin": text(report.margin),
        "operating_expenses": text(report.operating_expenses),
        "net_profit": text(report.net_profit),
        "known_profit": text(report.known_profit),
        "roi": rate(report.roi),
        "margin_percent": rate(report.margin_percent),
        "by_market": {
            market: {
                key: (str(value) if key == "sales" else text(Decimal(value)))  # type: ignore[arg-type]
                for key, value in values.items()
            }
            for market, values in sorted(report.by_market.items())
        },
        "by_channel": {
            channel: {
                key: (str(value) if key == "sales" else text(Decimal(value)))  # type: ignore[arg-type]
                for key, value in values.items()
            }
            for channel, values in sorted(report.by_channel.items())
        },
    }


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


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT NOT NULL,
    purchased_on TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    identifier TEXT,
    marketplace TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),
    shipping_cents INTEGER NOT NULL DEFAULT 0 CHECK (shipping_cents >= 0),
    other_cents INTEGER NOT NULL DEFAULT 0 CHECK (other_cents >= 0),
    condition TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_purchases_market ON purchases (market, purchased_on);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT NOT NULL,
    sold_on TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    identifier TEXT,
    channel TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    gross_cents INTEGER NOT NULL CHECK (gross_cents >= 0),
    shipping_charged_cents INTEGER NOT NULL DEFAULT 0 CHECK (shipping_charged_cents >= 0),
    marketplace_fees_cents INTEGER NOT NULL DEFAULT 0 CHECK (marketplace_fees_cents >= 0),
    shipping_cost_cents INTEGER NOT NULL DEFAULT 0 CHECK (shipping_cost_cents >= 0),
    other_cents INTEGER NOT NULL DEFAULT 0 CHECK (other_cents >= 0),
    cost_basis_cents INTEGER CHECK (cost_basis_cents IS NULL OR cost_basis_cents >= 0),
    purchase_id INTEGER REFERENCES purchases(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'paid' CHECK (status IN ('pending', 'paid', 'cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (cost_basis_cents IS NULL OR purchase_id IS NULL)
);

CREATE INDEX IF NOT EXISTS idx_sales_market ON sales (market, sold_on);
CREATE INDEX IF NOT EXISTS idx_sales_purchase ON sales (purchase_id);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT,
    spent_on TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'generale',
    description TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_expenses_market ON expenses (market, spent_on);
"""

SCHEMA_VERSION = "1"


class BusinessDatabase:
    """Repository del registro economico: acquisti, vendite, spese e report."""

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self.db = Database(path, read_only=read_only)

    @property
    def path(self) -> Path:
        return self.db.path

    def initialize(self) -> "BusinessDatabase":
        with self.db.transaction() as connection:
            connection.executescript(SCHEMA)
            connection.execute(
                "INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('version', ?)",
                (SCHEMA_VERSION,),
            )
        return self

    def add_purchase(self, purchase: Purchase) -> int:
        return self.db.execute(
            """
            INSERT INTO purchases (
                market, purchased_on, title, identifier, marketplace, quantity,
                unit_cost_cents, shipping_cents, other_cents, condition, notes,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                purchase.market,
                purchase.purchased_on.isoformat(),
                purchase.title,
                purchase.identifier,
                purchase.marketplace,
                purchase.quantity,
                to_cents(purchase.unit_cost),
                to_cents(purchase.shipping_cost),
                to_cents(purchase.other_cost),
                purchase.condition,
                purchase.notes,
                _now(),
            ),
        )

    def add_sale(self, sale: Sale) -> int:
        if sale.purchase_id is not None:
            purchase = self.get_purchase(sale.purchase_id)
            if purchase is None:
                raise ValueError(f"Acquisto {sale.purchase_id} non trovato")
            if purchase.market != sale.market:
                raise ValueError("Acquisto e vendita appartengono a mercati diversi")
            already_sold = self.sold_quantity(sale.purchase_id)
            if sale.status != "cancelled" and already_sold + sale.quantity > purchase.quantity:
                raise ValueError(
                    f"La quantità venduta complessiva ({already_sold + sale.quantity}) "
                    f"supera quella acquistata ({purchase.quantity})"
                )
            if sale.status == "cancelled" and sale.quantity > purchase.quantity:
                raise ValueError(
                    f"La quantità della singola vendita ({sale.quantity}) "
                    f"supera quella acquistata ({purchase.quantity})"
                )
        return self.db.execute(
            """
            INSERT INTO sales (
                market, sold_on, title, identifier, channel, quantity,
                gross_cents, shipping_charged_cents, marketplace_fees_cents,
                shipping_cost_cents, other_cents, cost_basis_cents,
                purchase_id, status, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sale.market,
                sale.sold_on.isoformat(),
                sale.title,
                sale.identifier,
                sale.channel,
                sale.quantity,
                to_cents(sale.gross_amount),
                to_cents(sale.shipping_charged),
                to_cents(sale.marketplace_fees),
                to_cents(sale.shipping_cost),
                to_cents(sale.other_cost),
                to_cents(sale.cost_basis),
                sale.purchase_id,
                sale.status,
                sale.notes,
                _now(),
            ),
        )

    def add_expense(self, expense: Expense) -> int:
        return self.db.execute(
            """
            INSERT INTO expenses (
                market, spent_on, category, description, amount_cents, notes,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                expense.market,
                expense.spent_on.isoformat(),
                expense.category,
                expense.description,
                to_cents(expense.amount),
                expense.notes,
                _now(),
            ),
        )

    def get_purchase(self, purchase_id: int) -> Purchase | None:
        row = self.db.query_one("SELECT * FROM purchases WHERE id = ?", (purchase_id,))
        return None if row is None else self._purchase_from_row(row)

    def get_sale(self, sale_id: int) -> Sale | None:
        row = self.db.query_one("SELECT * FROM sales WHERE id = ?", (sale_id,))
        return None if row is None else self._sale_from_row(row)

    def purchases(self, market: str | None = None) -> list[tuple[int, Purchase]]:
        if market:
            rows = self.db.query(
                "SELECT * FROM purchases WHERE market = ? ORDER BY purchased_on DESC, id DESC",
                (market,),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM purchases ORDER BY purchased_on DESC, id DESC"
            )
        return [(int(row["id"]), self._purchase_from_row(row)) for row in rows]

    def sales(self, market: str | None = None) -> list[tuple[int, Sale]]:
        if market:
            rows = self.db.query(
                "SELECT * FROM sales WHERE market = ? ORDER BY sold_on DESC, id DESC",
                (market,),
            )
        else:
            rows = self.db.query("SELECT * FROM sales ORDER BY sold_on DESC, id DESC")
        return [(int(row["id"]), self._sale_from_row(row)) for row in rows]

    def expenses(self, market: str | None = None) -> list[tuple[int, Expense]]:
        if market:
            rows = self.db.query(
                """
                SELECT * FROM expenses
                WHERE market = ? OR market IS NULL
                ORDER BY spent_on DESC, id DESC
                """,
                (market,),
            )
        else:
            rows = self.db.query("SELECT * FROM expenses ORDER BY spent_on DESC, id DESC")
        return [(int(row["id"]), self._expense_from_row(row)) for row in rows]

    def report(self, market: str | None = None, channel: str | None = None) -> BusinessReport:
        sales_rows = self.sales(market)
        purchases_by_id = {
            int(row["id"]): self._purchase_from_row(row)
            for row in (
                self.db.query("SELECT * FROM purchases")
                if not market
                else self.db.query("SELECT * FROM purchases WHERE market = ?", (market,))
            )
        }
        sale_items: list[tuple[int | None, Sale, Purchase | None]] = []
        for sale_id, sale in sales_rows:
            if channel is not None and sale.channel != channel:
                continue
            purchase = (
                purchases_by_id.get(sale.purchase_id)
                if sale.purchase_id is not None
                else None
            )
            if sale.purchase_id is not None and purchase is None:
                raise ValueError(
                    f"Vendita {sale_id}: acquisto {sale.purchase_id} non trovato"
                )
            sale_items.append((sale_id, sale, purchase))
        expense_items = [expense for _, expense in self.expenses(market)]
        return build_report(sale_items, expense_items)

    def sold_quantity(self, purchase_id: int) -> int:
        """Quantità già venduta, escludendo le vendite annullate."""
        value = self.db.scalar(
            """
            SELECT COALESCE(SUM(quantity), 0)
            FROM sales
            WHERE purchase_id = ? AND status <> 'cancelled'
            """,
            (purchase_id,),
        )
        return int(value or 0)

    def monthly_series(self, market: str | None = None) -> list[dict[str, Any]]:
        """Serie mensile con le stesse formule del report."""
        purchases_by_id = {purchase_id: purchase for purchase_id, purchase in self.purchases()}
        buckets: dict[str, dict[str, Any]] = {}

        def bucket(month: str) -> dict[str, Any]:
            return buckets.setdefault(
                month,
                {
                    "month": month,
                    "sales_count": 0,
                    "units_sold": 0,
                    "gross_receipts": ZERO,
                    "net_receipts": ZERO,
                    "cost_of_goods": ZERO,
                    "margin": ZERO,
                    "operating_expenses": ZERO,
                    "net_profit": ZERO,
                    "roi": None,
                    "purchases_count": 0,
                    "units_purchased": 0,
                    "purchase_cost": ZERO,
                },
            )

        for _, purchase in self.purchases(market):
            month = bucket(purchase.purchased_on.strftime("%Y-%m"))
            month["purchases_count"] += 1
            month["units_purchased"] += purchase.quantity
            month["purchase_cost"] = money(
                Decimal(month["purchase_cost"]) + purchase.total_cost
            )

        for sale_id, sale in self.sales(market):
            if sale.status == "cancelled":
                continue
            purchase = (
                purchases_by_id.get(sale.purchase_id)
                if sale.purchase_id is not None
                else None
            )
            if sale.purchase_id is not None and purchase is None:
                raise ValueError(
                    f"Vendita {sale_id}: acquisto {sale.purchase_id} non trovato"
                )
            economics = calculate_sale(sale, purchase=purchase, sale_id=sale_id)
            month = bucket(sale.sold_on.strftime("%Y-%m"))
            month["sales_count"] += 1
            month["units_sold"] += sale.quantity
            month["gross_receipts"] = money(
                Decimal(month["gross_receipts"]) + economics.gross_receipts
            )
            month["net_receipts"] = money(
                Decimal(month["net_receipts"]) + economics.net_receipts
            )
            month["cost_of_goods"] = money(
                Decimal(month["cost_of_goods"]) + economics.cost_of_goods
            )
            month["margin"] = money(
                Decimal(month["margin"])
                + economics.net_receipts
                - economics.cost_of_goods
            )

        for _, expense in self.expenses(market):
            month = bucket(expense.spent_on.strftime("%Y-%m"))
            month["operating_expenses"] = money(
                Decimal(month["operating_expenses"]) + expense.amount
            )

        for values in buckets.values():
            values["net_profit"] = money(
                Decimal(values["margin"]) - Decimal(values["operating_expenses"])
            )
            values["roi"] = safe_ratio(
                Decimal(values["net_profit"]),
                Decimal(values["cost_of_goods"]) + Decimal(values["operating_expenses"]),
            )
        return [buckets[key] for key in sorted(buckets)]

    def activity(self) -> dict[str, Any]:
        channels = [
            str(row["channel"])
            for row in self.db.query(
                "SELECT DISTINCT channel FROM sales ORDER BY channel COLLATE NOCASE"
            )
        ]
        markets: set[str] = set()
        for table in ("purchases", "sales"):
            markets.update(
                str(row["market"])
                for row in self.db.query(
                    f"SELECT DISTINCT market FROM {table} WHERE market <> ''"
                )
            )
        markets.update(
            str(row["market"])
            for row in self.db.query(
                "SELECT DISTINCT market FROM expenses WHERE market IS NOT NULL AND market <> ''"
            )
        )
        return {
            "last_purchase_on": self.db.scalar("SELECT MAX(purchased_on) FROM purchases"),
            "last_sale_on": self.db.scalar("SELECT MAX(sold_on) FROM sales"),
            "last_expense_on": self.db.scalar("SELECT MAX(spent_on) FROM expenses"),
            "channels": channels,
            "markets": sorted(markets),
        }

    def summary(self) -> dict[str, Any]:
        def count(table: str) -> int:
            return int(self.db.scalar(f"SELECT COUNT(*) FROM {table}") or 0)

        report = self.report()
        return {
            "purchases": count("purchases"),
            "sales": count("sales"),
            "expenses": count("expenses"),
            "gross_receipts": f"{report.gross_receipts:.2f}",
            "net_receipts": f"{report.net_receipts:.2f}",
            "cost_of_goods": f"{report.cost_of_goods:.2f}",
            "margin": f"{report.margin:.2f}",
            "operating_expenses": f"{report.operating_expenses:.2f}",
            "net_profit": f"{report.net_profit:.2f}",
            "roi": None if report.roi is None else f"{report.roi:.4f}",
            "uncosted_sales": report.uncosted_sales,
        }

    @staticmethod
    def _purchase_from_row(row: Any) -> Purchase:
        return Purchase(
            market=row["market"],
            purchased_on=_optional_date(row["purchased_on"]),
            title=row["title"],
            identifier=row["identifier"],
            marketplace=row["marketplace"],
            quantity=row["quantity"],
            unit_cost=from_cents(row["unit_cost_cents"]) or Decimal("0"),
            shipping_cost=from_cents(row["shipping_cents"]) or Decimal("0"),
            other_cost=from_cents(row["other_cents"]) or Decimal("0"),
            condition=row["condition"],
            notes=row["notes"],
        )

    @staticmethod
    def _sale_from_row(row: Any) -> Sale:
        return Sale(
            market=row["market"],
            sold_on=_optional_date(row["sold_on"]),
            title=row["title"],
            identifier=row["identifier"],
            channel=row["channel"],
            quantity=row["quantity"],
            gross_amount=from_cents(row["gross_cents"]) or Decimal("0"),
            shipping_charged=from_cents(row["shipping_charged_cents"]) or Decimal("0"),
            marketplace_fees=from_cents(row["marketplace_fees_cents"]) or Decimal("0"),
            shipping_cost=from_cents(row["shipping_cost_cents"]) or Decimal("0"),
            other_cost=from_cents(row["other_cents"]) or Decimal("0"),
            cost_basis=from_cents(row["cost_basis_cents"]),
            purchase_id=row["purchase_id"],
            status=row["status"],
            notes=row["notes"],
        )

    @staticmethod
    def _expense_from_row(row: Any) -> Expense:
        return Expense(
            market=row["market"],
            spent_on=_optional_date(row["spent_on"]),
            category=row["category"],
            description=row["description"],
            amount=from_cents(row["amount_cents"]) or Decimal("0"),
            notes=row["notes"],
        )
