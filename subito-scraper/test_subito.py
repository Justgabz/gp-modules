from __future__ import annotations

from decimal import Decimal

import pytest

from subito import (
    Listing,
    SubitoBrowseScraper,
    SubitoListing,
    SubitoScraper,
    SubitoScraperConfig,
)


class FakeScraper:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.calls = []

    def search_by_query(self, query, **kwargs):
        self.calls.append((query, kwargs))
        return self.results


def _listing(identifier="urn:1", title="Libro", price=10.0, url="https://www.subito.it/a"):
    return SubitoListing(
        id=identifier,
        title=title,
        price=price,
        shippable=True,
        city="Roma",
        date_display="oggi",
        url=url,
        matched_query="Libro",
    )


def test_find_resolves_title_maps_and_sorts_listings():
    scraper = FakeScraper(
        [
            _listing(identifier="urn:expensive", price=12.5),
            _listing(identifier="urn:no-price", price=None),
            _listing(identifier="urn:cheap", price=4.25),
        ]
    )
    resolver_calls = []

    def resolver(identifier):
        resolver_calls.append(identifier)
        return "Il nome della rosa"

    adapter = SubitoBrowseScraper(
        title_resolver=resolver,
        scraper=scraper,
        category="37",
        shippable_only=True,
    )

    listings = adapter.find("8804668237", limit=10)

    assert resolver_calls == ["8804668237"]
    assert scraper.calls == [
        (
            "Il nome della rosa",
            {"limit": 10, "category": "37", "shippable_only": True},
        )
    ]
    assert [listing.price for listing in listings] == [Decimal("4.25"), Decimal("12.5")]
    assert all(listing.identifier == "8804668237" for listing in listings)
    assert all(listing.marketplace == "Subito" for listing in listings)
    assert all(listing.currency == "EUR" for listing in listings)
    assert all(listing.shipping_cost is None for listing in listings)
    assert all(isinstance(listing, Listing) for listing in listings)
    assert listings[0].raw["id"] == "urn:cheap"


def test_find_skips_invalid_urls_and_respects_limit():
    scraper = FakeScraper(
        [
            _listing(identifier="urn:bad", price=1.0, url="/relative"),
            _listing(identifier="urn:2", price=3.0),
            _listing(identifier="urn:3", price=2.0),
        ]
    )
    adapter = SubitoBrowseScraper(
        title_resolver=lambda identifier: "Libro",
        scraper=scraper,
    )

    listings = adapter.find("9788804668237", limit=1)

    assert len(listings) == 1
    assert listings[0].price == Decimal("2.0")


def test_find_returns_empty_for_empty_identifier_without_resolving():
    scraper = FakeScraper()
    called = False

    def resolver(identifier):
        nonlocal called
        called = True
        return "Libro"

    adapter = SubitoBrowseScraper(title_resolver=resolver, scraper=scraper)

    assert adapter.find("   ") == []
    assert called is False
    assert scraper.calls == []


def test_find_returns_empty_when_title_is_not_resolved():
    scraper = FakeScraper([_listing()])
    adapter = SubitoBrowseScraper(title_resolver=lambda identifier: None, scraper=scraper)

    assert adapter.find("9788804668237") == []
    assert scraper.calls == []


def test_find_returns_empty_without_title_resolver():
    scraper = FakeScraper([_listing()])
    adapter = SubitoBrowseScraper(scraper=scraper)

    assert adapter.find("9788804668237") == []
    assert scraper.calls == []


def test_parse_ads_filters_blacklist_and_shippable_only():
    scraper = SubitoScraper(
        SubitoScraperConfig(blacklist_pattern=r"\b(cerco|scambio)\b")
    )
    payload = {
        "ads": [
            {
                "urn": "ok",
                "subject": "1984 George Orwell",
                "features": [
                    {"uri": "/price", "values": [{"key": "8.50"}]},
                    {"uri": "/item_shippable", "values": [{"key": "1"}]},
                ],
                "geo": {"town": {"value": "Milano"}},
                "dates": {"display": "oggi"},
                "urls": {"default": "https://www.subito.it/ok"},
            },
            {
                "urn": "blacklisted",
                "subject": "Cerco 1984 George Orwell",
                "features": [{"uri": "/price", "values": [{"key": "1"}]}],
                "urls": {"default": "https://www.subito.it/blacklisted"},
            },
            {
                "urn": "not-shippable",
                "subject": "1984 edizione economica",
                "features": [
                    {"uri": "/price", "values": [{"key": "3"}]},
                    {"uri": "/item_shippable", "values": [{"key": "0"}]},
                ],
                "urls": {"default": "https://www.subito.it/not-shippable"},
            },
        ]
    }

    parsed = scraper._parse_ads(payload, matched_query="1984", shippable_only=True)

    assert len(parsed) == 1
    assert parsed[0].id == "ok"
    assert parsed[0].price == 8.5
    assert parsed[0].shippable is True


def test_parse_ads_has_no_blacklist_by_default():
    scraper = SubitoScraper()
    payload = {
        "ads": [
            {
                "urn": "cerco",
                "subject": "Cerco 1984 George Orwell",
                "features": [{"uri": "/price", "values": [{"key": "5"}]}],
                "urls": {"default": "https://www.subito.it/cerco"},
            }
        ]
    }

    parsed = scraper._parse_ads(payload, matched_query="1984")

    assert [item.id for item in parsed] == ["cerco"]


def test_build_candidate_queries_shortens_title():
    scraper = SubitoScraper()

    queries = scraper.build_candidate_queries(
        "L'arte della vittoria. Autobiografia del fondatore della Nike (Oscar bestsellers)"
    )

    assert queries == ["arte della vittoria", "arte della"]


def test_listing_rejects_invalid_values():
    with pytest.raises(ValueError):
        Listing(title="", url="https://x.test", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="/relative", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="https://x.test", price=Decimal("-1"))
