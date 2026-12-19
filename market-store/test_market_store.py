from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from market_store import (
    BuybackQuote,
    Listing,
    MarketDatabase,
    Opportunity,
    from_cents,
    to_cents,
)

ISBN = "9780306406157"
ISBN2 = "9780131103627"


def _database(tmp_path: Path) -> MarketDatabase:
    return MarketDatabase(tmp_path / "books.db").initialize()


def _quote(
    identifier: str = ISBN,
    price: str | None = "12.50",
    *,
    error: str | None = None,
    item_type: str | None = "book",
) -> BuybackQuote:
    return BuybackQuote(
        provider="Momox",
        identifier=identifier,
        price=None if price is None else Decimal(price),
        title="Libro",
        item_type=item_type,
        error=error,
    )


def _listing(
    identifier: str = ISBN,
    *,
    url: str = "https://example.test/1",
    price: str = "5.00",
    marketplace: str = "eBay",
) -> Listing:
    return Listing(
        title="Libro",
        url=url,
        price=Decimal(price),
        currency="EUR",
        identifier=identifier,
        shipping_cost=Decimal("2.00"),
        marketplace=marketplace,
    )


def _opportunity(identifier: str = ISBN, *, url: str = "https://example.test/1") -> Opportunity:
    return Opportunity(
        identifier=identifier,
        title="Libro",
        marketplace="eBay",
        url=url,
        buy_price=Decimal("5.00"),
        buyback_price=Decimal("20.00"),
        inbound_shipping=Decimal("2.00"),
        outbound_shipping=Decimal("2.50"),
        platform_fee=Decimal("0.00"),
        packaging=Decimal("0.20"),
    )


def test_cents_round_trip():
    assert to_cents(Decimal("12.34")) == 1234
    assert to_cents(None) is None
    assert from_cents(1234) == Decimal("12.34")
    assert from_cents(None) is None


def test_initialize_creates_empty_schema(tmp_path):
    database = _database(tmp_path)
    summary = database.summary()
    assert summary["valuations"] == 0
    assert summary["listings"] == 0
    assert summary["opportunities"] == 0
    assert summary["searched_identifiers"] == 0


def test_upsert_valuation_keeps_history_and_current_state(tmp_path):
    database = _database(tmp_path)
    database.upsert_valuation(_quote())
    database.upsert_valuation(_quote(price="15.00"))

    current = database.get_valuation(ISBN)
    assert current is not None
    assert current.status == "offer"
    assert current.price == Decimal("15.00")
    assert database.summary()["valuations"] == 1
    assert database.summary()["valuation_history"] == 2
    assert database.summary()["offers_total"] == "15.00"


def test_upsert_valuation_records_no_offer_and_error(tmp_path):
    database = _database(tmp_path)
    database.upsert_valuation(_quote(ISBN, None))
    database.upsert_valuation(_quote(ISBN2, None, error="network error"))

    no_offer = database.get_valuation(ISBN)
    error = database.get_valuation(ISBN2)
    assert no_offer is not None and no_offer.status == "no_offer"
    assert error is not None and error.status == "error"
    assert error.error == "network error"
    assert database.summary()["by_status"] == {"no_offer": 1, "error": 1}


def test_valuation_records_are_serializable(tmp_path):
    database = _database(tmp_path)
    database.upsert_valuation(_quote())
    records = database.valuation_records()
    assert records[0]["identifier"] == ISBN
    assert records[0]["price"] == "12.50"
    json.dumps(records)


def test_listings_are_upserted_and_sorted_by_price(tmp_path):
    database = _database(tmp_path)
    database.save_listing(ISBN, _listing(url="https://example.test/a", price="9.00"))
    database.save_listing(ISBN, _listing(url="https://example.test/b", price="5.00"))
    database.save_listing(ISBN, _listing(url="https://example.test/a", price="7.50"))

    listings = database.listings_for(ISBN)
    assert [str(item.price) for item in listings] == ["5.00", "7.50"]
    assert len(database.listing_records()) == 2


def test_save_listings_writes_in_one_batch(tmp_path):
    database = _database(tmp_path)
    count = database.save_listings(
        ISBN,
        [
            _listing(url="https://example.test/a"),
            _listing(url="https://example.test/b"),
        ],
    )
    assert count == 2
    assert len(database.listings_for(ISBN)) == 2


def test_arbitrary_identifiers_are_accepted(tmp_path):
    database = _database(tmp_path)
    database.upsert_valuation(_quote("SKU-001"))
    database.save_listing("SKU-001", _listing("SKU-001"))
    database.mark_searched("SKU-001", "ebay")

    assert database.get_valuation("SKU-001").identifier == "SKU-001"
    assert database.searched_marketplaces("SKU-001") == {"ebay"}
    assert database.listings_for("SKU-001")[0].identifier == "SKU-001"
    with pytest.raises(ValueError, match="non valido"):
        database.save_listing("   ", _listing())


def test_replace_opportunities_discards_previous_rows(tmp_path):
    database = _database(tmp_path)
    database.replace_opportunities(
        ISBN,
        [
            _opportunity(url="https://example.test/a"),
            _opportunity(url="https://example.test/b"),
        ],
    )
    assert database.summary()["opportunities"] == 2

    database.replace_opportunities(
        ISBN, [_opportunity(url="https://example.test/c")]
    )
    records = database.opportunity_records()
    assert len(records) == 1
    assert records[0]["url"] == "https://example.test/c"
    assert records[0]["gross_margin"] == "15.00"
    assert records[0]["net_margin"] == "10.30"


def test_search_state_marks_and_clears(tmp_path):
    database = _database(tmp_path)
    assert database.searched_marketplaces(ISBN) == set()

    database.mark_searched(ISBN, "ebay")
    database.mark_searched(ISBN, "vinted")
    assert database.searched_marketplaces(ISBN) == {"ebay", "vinted"}
    assert database.summary()["searched_identifiers"] == 1

    database.clear_search_state(ISBN)
    assert database.searched_marketplaces(ISBN) == set()


def test_activity_reports_freshness_distribution_and_top_opportunity(tmp_path):
    database = _database(tmp_path)
    database.upsert_valuation(_quote())
    database.save_listing(ISBN, _listing(url="https://example.test/a", marketplace="eBay"))
    database.save_listing(ISBN, _listing(url="https://example.test/b", marketplace="Vinted"))
    database.replace_opportunities(ISBN, [_opportunity()])
    database.replace_opportunities(
        ISBN2,
        [
            Opportunity(
                identifier=ISBN2,
                title="Libro",
                marketplace="Vinted",
                url="https://example.test/v",
                buy_price=Decimal("4.00"),
                buyback_price=Decimal("20.00"),
                inbound_shipping=Decimal("2.00"),
                outbound_shipping=Decimal("2.50"),
                platform_fee=Decimal("0.00"),
                packaging=Decimal("0.20"),
            )
        ],
    )

    activity = database.activity()

    assert activity["last_valuation_at"] is not None
    assert activity["last_listing_at"] is not None
    assert activity["last_opportunity_at"] is not None
    assert activity["listings_by_marketplace"] == {"eBay": 1, "Vinted": 1}
    assert activity["opportunities_by_marketplace"] == {"eBay": 1, "Vinted": 1}
    top = activity["top_opportunity"]
    assert top is not None
    assert top["identifier"] == ISBN2
    assert top["net_margin"] == "11.30"
