from __future__ import annotations

import pytest

from http_scraper_base import MarketplaceError, MarketplaceScraper


class FakeResponse:
    def __init__(self, payload) -> None:
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeResponse({"ok": True})


class DummyScraper(MarketplaceScraper):
    def search(self, query: str) -> list[dict]:
        return [self.request("GET", f"https://example.test/{query}").json()]


def test_request_sets_user_agent_and_delays_only_after_first_call():
    session = FakeSession()
    slept: list[float] = []
    scraper = DummyScraper(
        session=session, delay_range=(0.5, 1.5), sleep=slept.append
    )

    assert scraper.search("a") == [{"ok": True}]
    assert scraper.search("b") == [{"ok": True}]

    assert len(session.calls) == 2
    method, url, kwargs = session.calls[0]
    assert method == "GET"
    assert url == "https://example.test/a"
    assert kwargs["headers"]["User-Agent"] in MarketplaceScraper.user_agents
    assert kwargs["timeout"] == 20
    assert len(slept) == 1
    assert 0.5 <= slept[0] <= 1.5


def test_custom_headers_are_preserved():
    session = FakeSession()
    scraper = DummyScraper(session=session, delay_range=(0, 0))

    scraper.request("GET", "https://example.test", headers={"User-Agent": "custom"})

    assert session.calls[0][2]["headers"]["User-Agent"] == "custom"


def test_report_forwards_progress_and_invalid_delay_rejected():
    messages: list[str] = []
    scraper = DummyScraper(session=FakeSession(), progress_callback=messages.append)
    scraper.report("ciao")
    assert messages == ["ciao"]

    with pytest.raises(ValueError):
        DummyScraper(session=FakeSession(), delay_range=(1, 0))


def test_marketplace_error_is_runtime_error():
    assert issubclass(MarketplaceError, RuntimeError)
