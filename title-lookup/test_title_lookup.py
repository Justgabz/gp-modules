from __future__ import annotations

from title_lookup import TitleIsbnResolver, TitleMatch


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.headers: dict[str, str] = {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.headers: dict[str, str] = {}
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        if self.responses:
            return self.responses.pop(0)
        return FakeResponse(404, {})


def _resolver(tmp_path, responses, **kwargs) -> TitleIsbnResolver:
    return TitleIsbnResolver(
        tmp_path / "cache.json",
        delay=0,
        sleep=lambda _: None,
        session=FakeSession(responses),
        **kwargs,
    )


def test_isbn_in_title_is_returned_without_network(tmp_path):
    session = FakeSession([])
    resolver = TitleIsbnResolver(
        tmp_path / "cache.json", session=session, sleep=lambda _: None, delay=0
    )

    match = resolver.resolve("Libro 9780306406157 usato")

    assert match is not None
    assert match.isbn == "9780306406157"
    assert match.source == "titolo"
    assert match.score == 1.0
    assert session.calls == []


def test_open_library_match_is_cached_on_disk(tmp_path):
    payload = {
        "docs": [
            {
                "title": "Il nome della rosa",
                "author_name": ["Umberto Eco"],
                "isbn": ["9788804668237"],
                "first_publish_year": 1980,
            }
        ]
    }
    resolver = _resolver(
        tmp_path,
        [FakeResponse(200, payload)],
        source="openlibrary",
        min_score=0.5,
    )

    match = resolver.resolve("Il nome della rosa. Edizione speciale")

    assert isinstance(match, TitleMatch)
    assert isbn_ok(match, "9788804668237")
    assert match.source == "openlibrary"
    resolver.save()
    assert (tmp_path / "cache.json").is_file()

    cached = TitleIsbnResolver(
        tmp_path / "cache.json",
        source="none",
        session=FakeSession([]),
        sleep=lambda _: None,
        delay=0,
    )
    again = cached.resolve("Il nome della rosa. Edizione speciale")
    assert again is not None
    assert again.isbn == "9788804668237"
    assert again.source == "openlibrary"


def isbn_ok(match: TitleMatch, expected: str) -> bool:
    return match.isbn == expected and match.score >= 0.5


def test_resolve_all_returns_candidates_above_threshold(tmp_path):
    payload = {
        "items": [
            {
                "volumeInfo": {
                    "title": "Il nome della rosa",
                    "authors": ["Umberto Eco"],
                    "industryIdentifiers": [
                        {"type": "ISBN_13", "identifier": "9788804668237"}
                    ],
                    "publishedDate": "1980",
                    "language": "it",
                }
            },
            {
                "volumeInfo": {
                    "title": "Il pendolo di Foucault",
                    "industryIdentifiers": [
                        {"type": "ISBN_13", "identifier": "9788845206323"}
                    ],
                    "publishedDate": "1988",
                }
            },
        ]
    }
    resolver = _resolver(
        tmp_path,
        [FakeResponse(200, payload)],
        source="google",
        min_score=0.5,
    )

    matches = resolver.resolve_all("Il nome della rosa")

    assert [match.isbn for match in matches] == ["9788804668237"]
    assert matches[0].source == "google"


def test_source_none_returns_none_and_invalid_arguments_are_rejected(tmp_path):
    resolver = _resolver(tmp_path, [], source="none")
    assert resolver.resolve("Titolo qualsiasi") is None

    import pytest

    with pytest.raises(ValueError):
        TitleIsbnResolver(tmp_path / "c.json", source="boh")
    with pytest.raises(ValueError):
        TitleIsbnResolver(tmp_path / "c.json", min_score=2)
    with pytest.raises(ValueError):
        TitleIsbnResolver(tmp_path / "c.json", delay=-1)
    with pytest.raises(ValueError):
        resolver.resolve_all("x", limit=-1)
