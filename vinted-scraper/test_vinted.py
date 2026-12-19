from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from vinted import Listing, VintedBrowseScraper

ISBN = "9780306406157"


class FakeVintedClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls: list[dict] = []

    def search(self, params):
        self.calls.append(dict(params))
        if self.pages == "repeat":
            return [_vinted_item(1, "Libro", "10.00")]
        return list(self.pages.get(int(params["page"]), []))


def _vinted_item(item_id: int, title: str, price: str):
    return SimpleNamespace(
        id=item_id,
        title=title,
        price=price,
        currency="EUR",
        url=f"/items/{item_id}-libro",
    )


def test_adapter_builds_absolute_urls_and_filters_price():
    client = FakeVintedClient(
        {
            1: [
                _vinted_item(1, "Libro valido", "10.00"),
                _vinted_item(2, "Troppo caro", "99.00"),
            ],
            2: [],
        }
    )
    scraper = VintedBrowseScraper(max_pages=3, request_delay=0, client=client)

    listings = scraper.search(ISBN, max_price=50)

    assert len(listings) == 1
    assert listings[0].url == "https://www.vinted.it/items/1-libro"
    assert listings[0].identifier == ISBN
    assert listings[0].marketplace == "Vinted"
    assert listings[0].price == Decimal("10.00")
    assert listings[0].raw == {
        "id": 1,
        "title": "Libro valido",
        "price": "10.00",
        "currency": "EUR",
        "url": "/items/1-libro",
    }


def test_adapter_stops_on_repeated_page():
    client = FakeVintedClient("repeat")
    scraper = VintedBrowseScraper(max_pages=5, request_delay=0, client=client)

    listings = scraper.search(ISBN)

    assert len(listings) == 1
    assert len(client.calls) == 2


def test_identifier_can_be_overridden_independently_from_query():
    client = FakeVintedClient({1: [_vinted_item(1, "Oggetto", "5.00")], 2: []})
    scraper = VintedBrowseScraper(max_pages=1, request_delay=0, client=client)

    listings = scraper.search("testo libero", identifier="target-123")

    assert listings[0].identifier == "target-123"
    assert client.calls[0]["search_text"] == "testo libero"


def test_find_uses_default_search():
    client = FakeVintedClient({1: [_vinted_item(1, "Libro", "10.00")], 2: []})
    scraper = VintedBrowseScraper(max_pages=2, request_delay=0, client=client)

    assert len(scraper.find(ISBN)) == 1


def test_replays_recorded_client_responses():
    store: dict = {}

    class RecordingClient:
        def __init__(self, inner):
            self.inner = inner

        def search(self, params):
            items = self.inner.search(params) or []
            store[tuple(sorted(params.items()))] = [
                {
                    field: getattr(item, field, None)
                    for field in ("id", "title", "price", "currency", "url")
                }
                for item in items
            ]
            return items

    class ReplayClient:
        def search(self, params):
            return [
                SimpleNamespace(**item)
                for item in store[tuple(sorted(params.items()))]
            ]

    recorder = VintedBrowseScraper(max_pages=1, request_delay=0, client=object())
    recorder.client = RecordingClient(
        FakeVintedClient({1: [_vinted_item(123, "Netter", "12.50")]})
    )
    assert len(recorder.search("9780306406157")) == 1

    replay = VintedBrowseScraper(max_pages=1, request_delay=0, client=ReplayClient())
    listings = replay.search("9780306406157", max_price=20)

    assert len(listings) == 1
    assert listings[0].identifier == "9780306406157"
    assert listings[0].price == Decimal("12.50")
    assert listings[0].url == "https://www.vinted.it/items/123-libro"
    assert listings[0].marketplace == "Vinted"


def test_listing_rejects_invalid_values():
    import pytest

    with pytest.raises(ValueError):
        Listing(title="", url="https://x.test", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="/relative", price=Decimal("1"))
    with pytest.raises(ValueError):
        Listing(title="t", url="https://x.test", price=Decimal("-1"))
