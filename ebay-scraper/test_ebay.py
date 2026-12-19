from __future__ import annotations

import json
from decimal import Decimal

import pytest
from curl_cffi.requests import RequestsError

from ebay import EbayBrowseScraper, EbayConfigurationError, Listing

ISBN = "9780306406157"


class FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self.text = json.dumps(payload)
        self.url = ""

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RequestsError(f"HTTP {self.status_code}", response=self)


class FakeEbaySession:
    def __init__(self, *, total: int = 1, items=None) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.total = total
        self.items = items if items is not None else [_ebay_item()]

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs))
        if url.endswith("/identity/v1/oauth2/token"):
            return FakeResponse({"access_token": "fixture-token"})
        return FakeResponse({"total": self.total, "itemSummaries": self.items})


def _ebay_item() -> dict:
    return {
        "itemId": "123",
        "title": "Libro usato",
        "itemWebUrl": "https://www.ebay.it/itm/123",
        "price": {"value": "5.00", "currency": "EUR"},
        "shippingOptions": [{"shippingCost": {"value": "2.00"}}],
    }


def test_adapter_finds_listing_from_search_response():
    session = FakeEbaySession()
    scraper = EbayBrowseScraper(
        client_id="id",
        client_secret="secret",
        session=session,
        delay_range=(0, 0),
    )

    listings = scraper.find(ISBN, limit=10)

    assert len(listings) == 1
    listing = listings[0]
    assert isinstance(listing, Listing)
    assert listing.identifier == ISBN
    assert listing.price == Decimal("5.00")
    assert listing.shipping_cost == Decimal("2.00")
    assert listing.marketplace == "eBay"
    assert listing.url == "https://www.ebay.it/itm/123"
    assert listing.raw == _ebay_item()
    assert any(call[1].endswith("/oauth2/token") for call in session.calls)
    search_calls = [call for call in session.calls if "item_summary/search" in call[1]]
    assert search_calls[0][2]["params"]["sort"] == "price"


def test_adapter_requires_credentials(monkeypatch):
    monkeypatch.delenv("EBAY_CLIENT_ID", raising=False)
    monkeypatch.delenv("EBAY_CLIENT_SECRET", raising=False)
    scraper = EbayBrowseScraper(session=FakeEbaySession(), delay_range=(0, 0))

    with pytest.raises(EbayConfigurationError):
        scraper.search(ISBN, 5)


def test_search_is_generic_text_query_without_default_category():
    session = FakeEbaySession()
    scraper = EbayBrowseScraper(
        client_id="id",
        client_secret="secret",
        session=session,
        delay_range=(0, 0),
    )

    listings = scraper.search(
        "harry potter",
        limit=5,
        identifier="item-1",
        category_ids=None,
        condition=None,
        currency=None,
        buying_options=(),
    )

    assert listings[0].identifier == "item-1"
    params = [call[2]["params"] for call in session.calls if "item_summary/search" in call[1]][0]
    assert params["q"] == "harry potter"
    assert "category_ids" not in params
    assert params["filter"] == ""


def test_default_filters_contain_no_book_category():
    session = FakeEbaySession()
    scraper = EbayBrowseScraper(
        client_id="id",
        client_secret="secret",
        session=session,
        delay_range=(0, 0),
    )

    scraper.search("orologio", limit=5)

    params = [call[2]["params"] for call in session.calls if "item_summary/search" in call[1]][0]
    assert "category_ids" not in params
    assert "buyingOptions:{FIXED_PRICE}" in params["filter"]
    assert "conditions:{USED_EXCELLENT|USED_VERY_GOOD|USED_GOOD|USED_ACCEPTABLE}" in params["filter"]
    assert "priceCurrency:EUR" in params["filter"]


def test_listing_rejects_invalid_values():
    with pytest.raises(ValueError):
        Listing(title="", url="https://x.test", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="/relative", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="https://x.test", price=Decimal("-1"))
