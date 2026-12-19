from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from money_ledger import (
    BusinessDatabase,
    Expense,
    Purchase,
    Sale,
    allocate_cost,
    build_report,
    calculate_sale,
    money,
    report_to_dict,
    safe_ratio,
)

DAY = date(2026, 3, 1)
PURCHASE_DAY = date(2026, 1, 10)
SALE_DAY = date(2026, 2, 5)


def _database(tmp_path: Path) -> BusinessDatabase:
    return BusinessDatabase(tmp_path / "business.db").initialize()


def _purchase(**overrides) -> Purchase:
    values = dict(
        market="books",
        purchased_on=PURCHASE_DAY,
        title="Libro",
        quantity=2,
        unit_cost=Decimal("5.00"),
        shipping_cost=Decimal("2.00"),
        other_cost=Decimal("0.00"),
    )
    values.update(overrides)
    return Purchase(**values)


def _sale(**overrides) -> Sale:
    values = dict(
        market="books",
        sold_on=SALE_DAY,
        title="Libro",
        quantity=1,
        gross_amount=Decimal("20.00"),
        shipping_charged=Decimal("3.00"),
        marketplace_fees=Decimal("2.00"),
        shipping_cost=Decimal("2.00"),
        other_cost=Decimal("0.00"),
        status="paid",
    )
    values.update(overrides)
    return Sale(**values)


def _db_purchase(**overrides) -> Purchase:
    values = dict(
        market="books",
        purchased_on=DAY,
        title="Libro",
        quantity=2,
        unit_cost=Decimal("5.00"),
        shipping_cost=Decimal("2.00"),
    )
    values.update(overrides)
    return Purchase(**values)


def _db_sale(**overrides) -> Sale:
    values = dict(
        market="books",
        sold_on=DAY,
        title="Libro",
        quantity=1,
        gross_amount=Decimal("20.00"),
        shipping_charged=Decimal("3.00"),
        marketplace_fees=Decimal("2.00"),
        shipping_cost=Decimal("2.00"),
        status="paid",
    )
    values.update(overrides)
    return Sale(**values)


def test_money_rounds_to_two_decimals_half_up():
    assert money("1.005") == Decimal("1.01")
    assert money(Decimal("2.344")) == Decimal("2.34")


def test_purchase_totals_and_landed_cost():
    purchase = _purchase()
    assert purchase.total_cost == Decimal("12.00")
    assert purchase.unit_landed_cost == Decimal("6.00")


def test_allocate_cost_uses_unit_landed_cost():
    purchase = _purchase()
    assert allocate_cost(purchase, 1) == Decimal("6.00")
    assert allocate_cost(purchase, 2) == Decimal("12.00")
    with pytest.raises(ValueError):
        allocate_cost(purchase, 0)
    with pytest.raises(ValueError):
        allocate_cost(purchase, 3)


def test_sale_receipts_follow_documented_formula():
    sale = _sale()
    assert sale.gross_receipts == Decimal("23.00")
    assert sale.sale_costs == Decimal("4.00")
    assert sale.net_receipts == Decimal("19.00")


def test_calculate_sale_with_linked_purchase():
    economics = calculate_sale(_sale(), purchase=_purchase(), sale_id=7)
    assert economics.sale_id == 7
    assert economics.gross_receipts == Decimal("23.00")
    assert economics.net_receipts == Decimal("19.00")
    assert economics.cost_of_goods == Decimal("6.00")
    assert economics.profit == Decimal("13.00")
    assert economics.cost_known is True
    assert economics.margin_percent == Decimal("0.6842")


def test_calculate_sale_uses_explicit_cost_basis():
    economics = calculate_sale(_sale(cost_basis=Decimal("4.50")))
    assert economics.cost_of_goods == Decimal("4.50")
    assert economics.profit == Decimal("14.50")
    assert economics.cost_known is True


def test_calculate_sale_without_cost_is_not_known_profit():
    economics = calculate_sale(_sale())
    assert economics.cost_known is False
    assert economics.cost_of_goods == Decimal("0.00")
    assert economics.profit == Decimal("0.00")


def test_calculate_sale_rejects_missing_or_mismatched_purchase():
    with pytest.raises(ValueError, match="non trovato"):
        calculate_sale(_sale(purchase_id=5))
    with pytest.raises(ValueError, match="mercati diversi"):
        calculate_sale(
            _sale(purchase_id=1), purchase=_purchase(market="games"), sale_id=1
        )


def test_sale_cannot_have_both_purchase_and_cost_basis():
    with pytest.raises(ValueError, match="non entrambi"):
        _sale(purchase_id=1, cost_basis=Decimal("4.00"))


def test_build_report_totals_profit_expenses_and_roi():
    linked = _sale()
    uncosted = _sale(
        gross_amount=Decimal("10.00"),
        shipping_charged=Decimal("0.00"),
        marketplace_fees=Decimal("0.00"),
        shipping_cost=Decimal("0.00"),
    )
    cancelled = _sale(gross_amount=Decimal("99.00"), status="cancelled")
    expenses = [Expense(spent_on=SALE_DAY, amount=Decimal("4.00"), category="software")]

    report = build_report(
        [
            (1, linked, _purchase()),
            (2, uncosted, None),
            (3, cancelled, None),
        ],
        expenses,
    )

    assert report.sales_count == 2
    assert report.cancelled_sales == 1
    assert report.uncosted_sales == 1
    assert report.gross_receipts == Decimal("33.00")
    assert report.net_receipts == Decimal("29.00")
    assert report.cost_of_goods == Decimal("6.00")
    assert report.margin == Decimal("23.00")
    assert report.operating_expenses == Decimal("4.00")
    assert report.net_profit == Decimal("19.00")
    assert report.known_profit == Decimal("13.00")
    assert report.roi == Decimal("1.9000")


def test_build_report_tracks_pending_per_market_and_channel():
    pending = _sale(status="pending", channel="Vinted")
    report = build_report([(1, pending, _purchase())], [])
    assert report.pending_receipts == Decimal("19.00")
    assert report.by_market["books"]["sales"] == 1
    assert report.by_market["books"]["net_receipts"] == Decimal("19.00")
    assert report.by_channel["Vinted"]["net_receipts"] == Decimal("19.00")


def test_safe_ratio_returns_none_on_zero_denominator():
    assert safe_ratio(Decimal("1"), Decimal("0")) is None
    assert safe_ratio(Decimal("1"), Decimal("4")) == Decimal("0.2500")


def test_report_to_dict_serializes_decimal_values_as_strings():
    report = build_report([(1, _sale(), _purchase())], [])
    payload = report_to_dict(report)
    assert payload["net_profit"] == "13.00"
    assert payload["roi"] == "2.1667"
    assert payload["by_market"]["books"]["sales"] == "1"
    assert payload["by_market"]["books"]["profit"] == "13.00"


def test_report_without_sales_has_no_roi():
    report = build_report([], [])
    assert report.roi is None
    assert report.net_profit == Decimal("0.00")


def test_purchase_round_trip(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase())
    purchase = database.get_purchase(purchase_id)
    assert purchase is not None
    assert purchase.unit_cost == Decimal("5.00")
    assert purchase.total_cost == Decimal("12.00")
    assert database.summary()["purchases"] == 1


def test_sale_can_link_purchase_in_same_market(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase())
    sale_id = database.add_sale(_db_sale(purchase_id=purchase_id))
    sale = database.get_sale(sale_id)
    assert sale is not None
    assert sale.purchase_id == purchase_id
    assert sale.net_receipts == Decimal("19.00")


def test_sale_rejects_missing_purchase(tmp_path):
    database = _database(tmp_path)
    with pytest.raises(ValueError, match="non trovato"):
        database.add_sale(_db_sale(purchase_id=999))


def test_sale_rejects_purchase_from_another_market(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase(market="games"))
    with pytest.raises(ValueError, match="mercati diversi"):
        database.add_sale(_db_sale(purchase_id=purchase_id))


def test_sale_rejects_quantity_above_purchase_quantity(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase(quantity=1))
    with pytest.raises(ValueError, match="supera quella acquistata"):
        database.add_sale(_db_sale(purchase_id=purchase_id, quantity=2))


def test_sales_are_reconciled_cumulatively(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase(quantity=2))

    database.add_sale(_db_sale(purchase_id=purchase_id, quantity=1))
    database.add_sale(_db_sale(purchase_id=purchase_id, quantity=1))
    assert database.sold_quantity(purchase_id) == 2

    with pytest.raises(ValueError, match="complessiva"):
        database.add_sale(_db_sale(purchase_id=purchase_id, quantity=1))


def test_cancelled_and_pending_sales_follow_reconciliation_rules(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase(quantity=2))

    database.add_sale(_db_sale(purchase_id=purchase_id, quantity=2, status="cancelled"))
    assert database.sold_quantity(purchase_id) == 0
    database.add_sale(_db_sale(purchase_id=purchase_id, quantity=1, status="pending"))
    assert database.sold_quantity(purchase_id) == 1

    with pytest.raises(ValueError, match="complessiva"):
        database.add_sale(_db_sale(purchase_id=purchase_id, quantity=2))


def test_monthly_series_uses_report_formulas(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase(quantity=2))
    database.add_sale(_db_sale(purchase_id=purchase_id, quantity=1))
    database.add_expense(Expense(spent_on=DAY, amount=Decimal("1.50")))

    series = database.monthly_series()

    assert len(series) == 1
    month = series[0]
    assert month["month"] == "2026-03"
    assert month["sales_count"] == 1
    assert month["purchase_cost"] == Decimal("12.00")
    assert month["net_receipts"] == Decimal("19.00")
    assert month["cost_of_goods"] == Decimal("6.00")
    assert month["margin"] == Decimal("13.00")
    assert month["operating_expenses"] == Decimal("1.50")
    assert month["net_profit"] == Decimal("11.50")


def test_expenses_can_be_global_or_market_specific(tmp_path):
    database = _database(tmp_path)
    database.add_expense(Expense(spent_on=DAY, amount=Decimal("3.00"), category="globale"))
    database.add_expense(
        Expense(market="books", spent_on=DAY, amount=Decimal("2.00"), category="libri")
    )
    assert database.summary()["expenses"] == 2
    assert len(database.expenses("books")) == 2
    assert len(database.expenses("games")) == 1


def test_report_aggregates_sales_cost_and_operating_expenses(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase())
    database.add_sale(_db_sale(purchase_id=purchase_id))
    database.add_sale(
        _db_sale(
            market="games",
            gross_amount=Decimal("10.00"),
            shipping_charged=Decimal("0.00"),
            marketplace_fees=Decimal("0.00"),
            shipping_cost=Decimal("0.00"),
            cost_basis=Decimal("4.00"),
        )
    )
    database.add_expense(Expense(spent_on=DAY, amount=Decimal("3.00")))
    database.add_expense(Expense(market="books", spent_on=DAY, amount=Decimal("2.00")))
    database.add_expense(Expense(market="games", spent_on=DAY, amount=Decimal("1.00")))

    report = database.report()
    assert report.sales_count == 2
    assert report.gross_receipts == Decimal("33.00")
    assert report.net_receipts == Decimal("29.00")
    assert report.cost_of_goods == Decimal("10.00")
    assert report.margin == Decimal("19.00")
    assert report.operating_expenses == Decimal("6.00")
    assert report.net_profit == Decimal("13.00")
    assert report.roi == Decimal("0.8125")


def test_report_can_filter_by_market_and_keeps_global_expenses(tmp_path):
    database = _database(tmp_path)
    purchase_id = database.add_purchase(_db_purchase())
    database.add_sale(_db_sale(purchase_id=purchase_id))
    database.add_sale(
        _db_sale(
            market="games",
            gross_amount=Decimal("10.00"),
            shipping_charged=Decimal("0.00"),
            marketplace_fees=Decimal("0.00"),
            shipping_cost=Decimal("0.00"),
            cost_basis=Decimal("4.00"),
        )
    )
    database.add_expense(Expense(spent_on=DAY, amount=Decimal("3.00")))
    database.add_expense(Expense(market="books", spent_on=DAY, amount=Decimal("2.00")))
    database.add_expense(Expense(market="games", spent_on=DAY, amount=Decimal("1.00")))

    books = database.report("books")
    assert books.sales_count == 1
    assert books.net_receipts == Decimal("19.00")
    assert books.cost_of_goods == Decimal("6.00")
    assert books.operating_expenses == Decimal("5.00")
    assert books.net_profit == Decimal("8.00")
    assert books.roi == Decimal("0.7273")

    games = database.report("games")
    assert games.sales_count == 1
    assert games.net_receipts == Decimal("10.00")
    assert games.cost_of_goods == Decimal("4.00")
    assert games.operating_expenses == Decimal("4.00")
    assert games.net_profit == Decimal("2.00")
    assert games.roi == Decimal("0.2500")


def test_report_ignores_cancelled_sales_and_counts_uncosted(tmp_path):
    database = _database(tmp_path)
    database.add_sale(_db_sale())
    database.add_sale(_db_sale(gross_amount=Decimal("99.00"), status="cancelled"))

    report = database.report()
    assert report.sales_count == 1
    assert report.cancelled_sales == 1
    assert report.uncosted_sales == 1
    assert report.known_profit == Decimal("0.00")
    assert report.net_profit == Decimal("19.00")
