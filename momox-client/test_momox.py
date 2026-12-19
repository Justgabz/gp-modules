from __future__ import annotations

import json
from decimal import Decimal

import pytest

from momox import MomoxClient, ProviderConfigurationError, Quote

ENDPOINT = "https://www.momox.it/api/v4/media/offer/"


class FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self.text = json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, payload, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload, self.status_code)


def _offer_payload():
    return {
        "status": "offer",
        "price": "20.00",
        "demand_rating": 4,
        "warehouse_status": 1,
        "product": {"type": "book", "title": "Test book"},
    }


def test_offer_fixture_is_mapped_to_quote_with_raw():
    session = FakeSession(_offer_payload())
    client = MomoxClient(
        api_token="not-written-to-fixture",
        session=session,
        min_delay=0,
        max_delay=0,
        retries=0,
        sleep=lambda _: None,
    )

    result = client.lookup("9780306406157")

    assert isinstance(result, Quote)
    assert result.status == "offer"
    assert result.available is True
    assert result.identifier == "9780306406157"
    assert result.price == Decimal("20.00")
    assert result.title == "Test book"
    assert result.item_type == "book"
    assert result.demand_rating == 4
    assert result.warehouse_status == 1
    assert result.error is None
    assert result.raw == _offer_payload()

    url, kwargs = session.calls[0]
    assert url == ENDPOINT
    assert kwargs["params"] == {"ean": "9780306406157"}
    assert kwargs["headers"]["X-API-TOKEN"] == "not-written-to-fixture"
    assert kwargs["timeout"] == 10


def test_no_offer_is_not_an_error():
    session = FakeSession(
        {"status": "no_offer", "price": None, "product": {"type": "book"}}
    )
    client = MomoxClient(
        api_token="test",
        session=session,
        min_delay=0,
        max_delay=0,
        retries=0,
        sleep=lambda _: None,
    )

    result = client.lookup("9780306406157")

    assert result.status == "no_offer"
    assert result.available is False
    assert result.price is None
    assert result.error is None


def test_requires_token():
    client = MomoxClient(api_token="", session=object(), min_delay=0.0)

    with pytest.raises(ProviderConfigurationError, match="token non configurato"):
        client.lookup("9780306406157")


def test_rejects_empty_identifier():
    client = MomoxClient(api_token="token", session=object())

    with pytest.raises(ValueError, match="non valido"):
        client.lookup("   ")


def test_invalid_price_is_reported_as_error():
    session = FakeSession({"status": "offer", "price": "-1", "product": {}})
    client = MomoxClient(
        api_token="token",
        session=session,
        min_delay=0,
        max_delay=0,
        retries=0,
        sleep=lambda _: None,
    )

    result = client.lookup("X1")

    assert result.status == "error"
    assert result.error is not None
    assert "invalid price" in result.error


def test_token_comes_from_environment(monkeypatch):
    monkeypatch.setenv("MOMOX_API_TOKEN", "env-token")
    session = FakeSession(_offer_payload())
    client = MomoxClient(
        session=session, min_delay=0, max_delay=0, retries=0, sleep=lambda _: None
    )

    client.lookup("9780306406157")

    assert session.calls[0][1]["headers"]["X-API-TOKEN"] == "env-token"
