"""Resolve a title to an ISBN using public book catalogues (Google Books, Open Library).

The resolver queries public JSON APIs and caches every answer on disk, so a
title is looked up at most once. Matching is conservative: token-based
similarity, year hints and a configurable threshold. The cache path is
mandatory, and session, sleep, API key and country are injectable for offline
tests and non-Italian catalogues.
"""

from __future__ import annotations

import json
import os
import random
import re
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Iterable

import requests

__all__ = [
    "DEFAULT_DELAY_SECONDS",
    "DEFAULT_MIN_SCORE",
    "GOOGLE_BOOKS_URL",
    "OPEN_LIBRARY_URL",
    "TITLE_SOURCES",
    "TitleIsbnResolver",
    "TitleLookupError",
    "TitleMatch",
]

GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
DEFAULT_MIN_SCORE = 0.65
DEFAULT_DELAY_SECONDS = 1.0
TITLE_SOURCES = ("auto", "google", "openlibrary", "none")
_USER_AGENT = "title-isbn-lookup/1.0 (personal title research)"

_ISBN_SCAN = re.compile(r"(?<!\d)(?:97[89][-\s]?)?(?:\d[-\s]?){9}[\dXx](?!\d)")

_STOPWORDS = {
    "a",
    "ad",
    "agli",
    "ai",
    "al",
    "alla",
    "alle",
    "con",
    "da",
    "dal",
    "dalla",
    "dalle",
    "dei",
    "del",
    "della",
    "delle",
    "di",
    "e",
    "ed",
    "gli",
    "i",
    "il",
    "in",
    "la",
    "le",
    "lo",
    "nel",
    "nella",
    "o",
    "per",
    "su",
    "sul",
    "sulla",
    "tra",
    "fra",
    "un",
    "una",
    "uno",
    # rumore tipico degli annunci
    "annuncio",
    "come",
    "edizione",
    "libri",
    "libro",
    "nuova",
    "nuovo",
    "ottimo",
    "testo",
    "testi",
    "usato",
    "vendesi",
    "volume",
}


def _normalize_isbn(value: str) -> str | None:
    candidate = re.sub(r"[\s-]", "", value or "").upper()
    if len(candidate) == 10 and _is_valid_isbn10(candidate):
        return candidate
    if len(candidate) == 13 and candidate.isdigit() and _is_valid_gtin(candidate):
        return candidate
    return None


def _find_isbns(value: str) -> list[str]:
    candidates = _ISBN_SCAN.findall(value or "")
    candidates.extend(re.findall(r"(?<!\d)97[89](?:[-\s]?\d){10}(?!\d)", value or ""))
    found: list[str] = []
    for candidate in candidates:
        normalized = _normalize_isbn(candidate)
        if normalized and normalized not in found:
            found.append(normalized)
    return found


def _is_valid_isbn10(value: str) -> bool:
    return (
        sum(
            (10 - index) * (10 if char == "X" else int(char))
            for index, char in enumerate(value)
        )
        % 11
        == 0
    )


def _is_valid_gtin(value: str) -> bool:
    if not value.isdigit() or len(value) not in (8, 12, 13, 14):
        return False
    return _gtin_check_digit(value[:-1]) == int(value[-1])


def _gtin_check_digit(stem: str) -> int:
    weighted = sum(
        int(digit) * (3 if (len(stem) - index) % 2 == 1 else 1)
        for index, digit in enumerate(stem)
    )
    return (10 - weighted % 10) % 10


@dataclass(frozen=True)
class TitleMatch:
    """An ISBN resolved from a title."""

    isbn: str
    title: str
    source: str
    score: float
    year: int | None = None


@dataclass(frozen=True)
class _Candidate:
    isbn: str
    title: str
    year: int | None = None
    language: str | None = None


class TitleLookupError(RuntimeError):
    """Raised when a catalogue cannot answer a title lookup."""


class TitleIsbnResolver:
    """Resolve titles to ISBNs with caching and conservative matching."""

    def __init__(
        self,
        cache_path: str | Path,
        *,
        source: str = "auto",
        delay: float = DEFAULT_DELAY_SECONDS,
        min_score: float = DEFAULT_MIN_SCORE,
        api_key: str | None = None,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        country: str = "IT",
    ) -> None:
        if source not in TITLE_SOURCES:
            raise ValueError(
                f"Fonte titoli non valida: {source!r}. "
                f"Scegli tra: {', '.join(TITLE_SOURCES)}."
            )
        if delay < 0:
            raise ValueError("Il ritardo per la ricerca titoli non può essere negativo.")
        if not 0 <= min_score <= 1:
            raise ValueError("La soglia di somiglianza deve essere tra 0 e 1.")

        self.cache_path = Path(cache_path)
        self.source = source
        self.delay = delay
        self.min_score = min_score
        self.country = country
        self.api_key = (
            os.getenv("GOOGLE_BOOKS_API_KEY", "") if api_key is None else api_key
        ).strip()
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", _USER_AGENT)
        self._sleep = sleep
        self._last_request: float | None = None
        self._disabled_sources: set[str] = set()
        self._cache = _load_title_cache(self.cache_path)
        self._dirty = False
        self.last_error: str | None = None

    # -- public API ---------------------------------------------------------

    @property
    def providers(self) -> tuple[str, ...]:
        if self.source == "auto":
            return ("google", "openlibrary") if self.api_key else ("openlibrary",)
        if self.source == "none":
            return ()
        return (self.source,)

    def resolve(self, title: str) -> TitleMatch | None:
        """Return the best ISBN for *title*, or ``None`` when unsure."""
        title = " ".join(title.split())
        if not title:
            return None

        direct = _find_isbns(title)
        if direct:
            return TitleMatch(
                isbn=direct[0],
                title=title,
                source="titolo",
                score=1.0,
                year=_first_year(title),
            )

        cache_key = _cache_key(title)
        cached = self._cache.get(cache_key)
        if cached is not None:
            cached_matches = _cached_matches(cached, title)
            if cached_matches is not None:
                for match in cached_matches:
                    if match.score >= self.min_score:
                        return match
                return None
            legacy_match = _match_from_cache(cached, title)
            return legacy_match

        if not self.providers:
            return None

        self.last_error = None
        had_answer = False
        errors: list[str] = []
        for provider in self.providers:
            if provider in self._disabled_sources:
                continue
            try:
                candidates = self._fetch_candidates(provider, title)
            except TitleLookupError as exc:
                # Disable the source for the rest of the run: retrying every
                # title would only make a quota/rate-limit problem worse.
                self._disabled_sources.add(provider)
                errors.append(str(exc))
                continue
            had_answer = True
            best = _best_candidate(title, candidates, self.min_score)
            if best is not None:
                candidate, score = best
                self._cache[cache_key] = {
                    "title": title,
                    "isbn": candidate.isbn,
                    "source": provider,
                    "matched_title": candidate.title,
                    "score": round(score, 4),
                    "year": candidate.year,
                }
                self._dirty = True
                self._maybe_save()
                return TitleMatch(
                    isbn=candidate.isbn,
                    title=candidate.title,
                    source=provider,
                    score=score,
                    year=candidate.year,
                )

        if had_answer:
            # Remember titles that the catalogues know but that do not match
            # confidently, to avoid paying for the same lookup again.
            self._cache[cache_key] = {
                "title": title,
                "isbn": None,
                "source": None,
                "matched_title": None,
                "score": 0.0,
                "year": None,
            }
            self._dirty = True
            self._maybe_save()
        elif errors:
            self.last_error = "; ".join(errors)
        return None

    def resolve_all(
        self,
        title: str,
        *,
        min_score: float | None = None,
        limit: int = 0,
        expand_cached: bool = True,
    ) -> list[TitleMatch]:
        """Return every plausible ISBN for *title*, best match first.

        Keeps all editions/candidates that pass the similarity threshold instead
        of a single one. ``limit=0`` means no limit.
        """
        title = " ".join(title.split())
        if not title:
            return []
        if limit < 0:
            raise ValueError("Il limite di edizioni non può essere negativo.")
        threshold = self.min_score if min_score is None else min_score

        direct = _find_isbns(title)
        if direct:
            return [
                TitleMatch(
                    isbn=isbn,
                    title=title,
                    source="titolo",
                    score=1.0,
                    year=_first_year(title),
                )
                for isbn in direct[: limit or None]
            ]

        cache_key = _cache_key(title)
        cached = self._cache.get(cache_key)
        legacy_match: TitleMatch | None = None
        if cached is not None:
            cached_matches = _cached_matches(cached, title)
            if cached_matches is not None:
                filtered = [match for match in cached_matches if match.score >= threshold]
                return filtered[:limit] if limit else filtered
            legacy_match = _match_from_cache(cached, title)
            if not expand_cached:
                return [legacy_match] if legacy_match else []

        if not self.providers:
            return [legacy_match] if legacy_match else []

        self.last_error = None
        had_answer = False
        errors: list[str] = []
        collected: list[tuple[str, _Candidate, float]] = []
        for provider in self.providers:
            if provider in self._disabled_sources:
                continue
            try:
                candidates = self._fetch_candidates(provider, title)
            except TitleLookupError as exc:
                self._disabled_sources.add(provider)
                errors.append(str(exc))
                continue
            had_answer = True
            for candidate, score in _rank_candidates(title, candidates, 0.0):
                collected.append((provider, candidate, score))

        if not had_answer:
            if errors:
                self.last_error = "; ".join(errors)
            fallback = (
                [legacy_match]
                if legacy_match is not None and legacy_match.score >= threshold
                else []
            )
            return fallback[:limit] if limit else fallback

        unique: dict[str, tuple[str, _Candidate, float]] = {}
        for provider, candidate, score in collected:
            current = unique.get(candidate.isbn)
            if current is None or _candidate_sort_key(
                candidate, score
            ) > _candidate_sort_key(current[1], current[2]):
                unique[candidate.isbn] = (provider, candidate, score)
        ordered = sorted(
            unique.values(),
            key=lambda item: _candidate_sort_key(item[1], item[2]),
            reverse=True,
        )

        self._cache[cache_key] = _cache_entry(title, ordered)
        self._dirty = True
        self._maybe_save()

        matches = [
            TitleMatch(
                isbn=candidate.isbn,
                title=candidate.title,
                source=provider,
                score=score,
                year=candidate.year,
            )
            for provider, candidate, score in ordered
        ]
        if (
            legacy_match is not None
            and legacy_match.score >= threshold
            and legacy_match.isbn not in {match.isbn for match in matches}
        ):
            matches.append(legacy_match)
            matches.sort(key=_match_sort_key, reverse=True)

        filtered = [match for match in matches if match.score >= threshold]
        return filtered[:limit] if limit else filtered

    def save(self, force: bool = False) -> None:
        if self._dirty or force:
            _save_title_cache(self.cache_path, self._cache)
            self._dirty = False

    def close(self) -> None:
        self.save()
        close = getattr(self.session, "close", None)
        if callable(close):
            close()

    def __enter__(self) -> "TitleIsbnResolver":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- providers ----------------------------------------------------------

    def _fetch_candidates(self, provider: str, title: str) -> list[_Candidate]:
        queries = _query_variants(title)
        if not queries:
            return []
        if provider == "google":
            candidates = self._google_candidates(queries[0])
            if not candidates and len(queries) > 1:
                candidates = self._google_candidates(queries[1])
            return candidates
        if provider == "openlibrary":
            candidates = self._openlibrary_candidates(queries[0])
            if not candidates and len(queries) > 1:
                candidates = self._openlibrary_candidates(queries[1])
            return candidates
        raise ValueError(f"Provider titoli sconosciuto: {provider!r}")

    def _google_candidates(self, query: str) -> list[_Candidate]:
        params: dict[str, Any] = {
            "q": f'intitle:"{query.replace(chr(34), " ")}"',
            "maxResults": 20,
        }
        if self.country:
            params["country"] = self.country
        if self.api_key:
            params["key"] = self.api_key
        try:
            data = self._get_json(GOOGLE_BOOKS_URL, params)
        except TitleLookupError as exc:
            raise TitleLookupError(f"Google Books: {exc}") from exc

        candidates: list[_Candidate] = []
        for item in data.get("items") or []:
            info = item.get("volumeInfo") or {}
            if not isinstance(info, dict):
                continue
            isbn = _google_isbn(info.get("industryIdentifiers") or [])
            if not isbn:
                continue
            parts = [info.get("title"), info.get("subtitle")]
            authors = info.get("authors") or []
            if isinstance(authors, list):
                parts.extend(authors)
            display_title = " ".join(
                str(part).strip()
                for part in parts
                if isinstance(part, str) and part.strip()
            )
            if not display_title:
                continue
            candidates.append(
                _Candidate(
                    isbn=isbn,
                    title=display_title,
                    year=_first_year(info.get("publishedDate")),
                    language=str(info.get("language") or "").lower() or None,
                )
            )
        return candidates

    def _openlibrary_candidates(self, query: str) -> list[_Candidate]:
        params = {
            "q": query,
            "limit": 20,
            "fields": (
                "key,title,subtitle,author_name,first_publish_year,"
                "isbn,edition_count,language"
            ),
        }
        try:
            data = self._get_json(OPEN_LIBRARY_URL, params)
        except TitleLookupError as exc:
            raise TitleLookupError(f"Open Library: {exc}") from exc

        candidates: list[_Candidate] = []
        for document in data.get("docs") or []:
            if not isinstance(document, dict):
                continue
            isbn = _openlibrary_isbn(document.get("isbn") or [])
            if not isbn:
                continue
            parts = [document.get("title"), document.get("subtitle")]
            authors = document.get("author_name") or []
            if isinstance(authors, list):
                parts.extend(authors)
            display_title = " ".join(
                str(part).strip()
                for part in parts
                if isinstance(part, str) and part.strip()
            )
            if not display_title:
                continue
            language = document.get("language") or []
            candidates.append(
                _Candidate(
                    isbn=isbn,
                    title=display_title,
                    year=_first_year(document.get("first_publish_year")),
                    language=(
                        str(language[0]).lower()
                        if isinstance(language, list) and language
                        else None
                    ),
                )
            )
        return candidates

    # -- HTTP / cache -------------------------------------------------------

    def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        last_error: str | None = None
        for attempt in range(2):
            self._wait()
            try:
                response = self.session.get(url, params=params, timeout=20)
            except requests.RequestException as exc:
                last_error = f"errore di rete: {exc}"
                if attempt == 0:
                    self._sleep(2.0)
                    continue
                raise TitleLookupError(last_error) from exc

            if response.status_code == 200:
                try:
                    data = response.json()
                except ValueError as exc:
                    raise TitleLookupError(f"risposta JSON non valida: {exc}") from exc
                if not isinstance(data, dict):
                    raise TitleLookupError("risposta JSON inattesa")
                return data

            if response.status_code in (403, 429, 500, 502, 503, 504):
                last_error = f"HTTP {response.status_code}"
                if attempt == 0 and response.status_code != 403:
                    retry_after = _retry_after(response.headers.get("Retry-After"))
                    self._sleep(min(retry_after or 2.0, 30.0))
                    continue
                raise TitleLookupError(last_error)

            raise TitleLookupError(f"HTTP {response.status_code}")

        raise TitleLookupError(last_error or "errore sconosciuto")

    def _wait(self) -> None:
        now = time.monotonic()
        if self._last_request is not None and self.delay > 0:
            pause = self.delay - (now - self._last_request)
            if pause > 0:
                self._sleep(pause + random.uniform(0, self.delay * 0.15))
        self._last_request = time.monotonic()

    def _maybe_save(self) -> None:
        # Writing after every lookup would rewrite a multi-megabyte JSON file.
        if len(self._cache) % 20 == 0:
            self.save()


# ---------------------------------------------------------------------------
# matching helpers


def _query_variants(title: str) -> list[str]:
    """Return one or two useful query strings, from most to least specific."""
    cleaned = _clean_display_title(title)
    if not cleaned:
        return []
    variants = [cleaned]
    without_suffix = re.split(r"\s+[–—-]\s+", cleaned, maxsplit=1)[0].strip()
    if without_suffix and without_suffix not in variants:
        variants.append(without_suffix)
    return variants


def _clean_display_title(title: str) -> str:
    text = re.sub(r"\[[^\]]*\]", " ", title)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[\u2018\u2019`´]", "'", text)
    text = re.sub(r"[\u201c\u201d]", '"', text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -–—|,;:")


def _normalize_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.lower().replace("&", " e ")
    tokens = re.findall(r"[a-z0-9]+", text)
    result: list[str] = []
    for token in tokens:
        if token in _STOPWORDS:
            continue
        if len(token) < 2:
            continue
        result.append(token)
    return result


def _similarity(query: str, candidate: str) -> float:
    query_tokens = _normalize_tokens(query)
    candidate_tokens = _normalize_tokens(candidate)
    if len(query_tokens) < 2 or not candidate_tokens:
        return 0.0

    query_set = set(query_tokens)
    candidate_set = set(candidate_tokens)
    overlap = len(query_set & candidate_set)
    if overlap < 2:
        return 0.0

    containment = overlap / min(len(query_set), len(candidate_set))
    jaccard = overlap / len(query_set | candidate_set)
    ratio = SequenceMatcher(
        None, " ".join(query_tokens), " ".join(candidate_tokens)
    ).ratio()
    return max(ratio, 0.8 * containment + 0.2 * jaccard)


def _year_score_adjustment(title: str, candidate_year: int | None) -> float:
    years = _years(title)
    if not years:
        return 0.0
    if candidate_year is None:
        return -0.05
    if candidate_year in years:
        return 0.15
    if min(years) <= candidate_year <= max(years):
        return 0.05
    return -0.20


def _rank_candidates(
    title: str, candidates: Iterable[_Candidate], min_score: float
) -> list[tuple[_Candidate, float]]:
    """Score candidates and return those above *min_score*, best first."""
    ranked: list[tuple[_Candidate, float]] = []
    for candidate in candidates:
        score = _similarity(title, candidate.title)
        if score <= 0:
            continue
        score = max(0.0, min(1.0, score + _year_score_adjustment(title, candidate.year)))
        if score < min_score:
            continue
        ranked.append((candidate, score))
    ranked.sort(key=lambda item: _candidate_sort_key(item[0], item[1]), reverse=True)
    return ranked


def _best_candidate(
    title: str, candidates: Iterable[_Candidate], min_score: float
) -> tuple[_Candidate, float] | None:
    ranked = _rank_candidates(title, candidates, min_score)
    return ranked[0] if ranked else None


def _match_sort_key(match: TitleMatch) -> tuple[float, int]:
    return (round(match.score, 6), match.year or 0)


def _candidate_sort_key(candidate: _Candidate, score: float) -> tuple[float, int, int]:
    return (
        round(score, 6),
        candidate.year or 0,
        1 if candidate.language in {"it", "ita"} else 0,
    )


def _years(text: Any) -> list[int]:
    if not isinstance(text, str):
        return []
    return [int(year) for year in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", text)]


def _first_year(value: Any) -> int | None:
    years = _years(value if isinstance(value, str) else str(value or ""))
    return years[0] if years else None


def _google_isbn(identifiers: Any) -> str | None:
    if not isinstance(identifiers, list):
        return None
    valid: list[str] = []
    for identifier in identifiers:
        if not isinstance(identifier, dict):
            continue
        value = _normalize_isbn(str(identifier.get("identifier") or ""))
        if value:
            valid.append(value)
    return _prefer_isbn13(valid)


def _openlibrary_isbn(values: Any) -> str | None:
    if not isinstance(values, list):
        return None
    valid: list[str] = []
    for value in values:
        isbn = _normalize_isbn(str(value))
        if isbn:
            valid.append(isbn)
    return _prefer_isbn13(valid)


def _prefer_isbn13(values: list[str]) -> str | None:
    for value in values:
        if len(value) == 13:
            return value
    return values[0] if values else None


def _retry_after(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _cache_key(title: str) -> str:
    return " ".join(_normalize_tokens(title)) or title.lower().strip()


def _match_from_cache(cached: dict[str, Any], fallback_title: str) -> TitleMatch | None:
    """Read the single-ISBN cache format."""
    isbn = _normalize_isbn(str(cached.get("isbn") or ""))
    if not isbn:
        return None
    matched_title = str(cached.get("matched_title") or fallback_title)
    return TitleMatch(
        isbn=isbn,
        title=matched_title,
        source=str(cached.get("source") or "cache"),
        score=float(cached.get("score") or 0.0),
        year=_first_year(matched_title),
    )


def _cached_matches(
    cached: dict[str, Any], fallback_title: str
) -> list[TitleMatch] | None:
    """Return all cached matches, or ``None`` for the old single-ISBN format."""
    raw = cached.get("matches")
    if raw is None:
        return None
    matches: list[TitleMatch] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            isbn = _normalize_isbn(str(item.get("isbn") or ""))
            if not isbn:
                continue
            matched_title = str(item.get("title") or fallback_title)
            matches.append(
                TitleMatch(
                    isbn=isbn,
                    title=matched_title,
                    source=str(item.get("source") or "cache"),
                    score=float(item.get("score") or 0.0),
                    year=_first_year(item.get("year") or matched_title),
                )
            )
    matches.sort(key=_match_sort_key, reverse=True)
    return matches


def _cache_entry(
    title: str, ordered: list[tuple[str, _Candidate, float]]
) -> dict[str, Any]:
    """Build a cache entry keeping all editions plus the best-match fields."""
    matches = [
        {
            "isbn": candidate.isbn,
            "title": candidate.title,
            "source": provider,
            "score": round(score, 4),
            "year": candidate.year,
        }
        for provider, candidate, score in ordered
    ]
    if not ordered:
        return {
            "title": title,
            "matches": [],
            "isbn": None,
            "source": None,
            "matched_title": None,
            "score": 0.0,
            "year": None,
        }
    provider, candidate, score = ordered[0]
    return {
        "title": title,
        "matches": matches,
        "isbn": candidate.isbn,
        "source": provider,
        "matched_title": candidate.title,
        "score": round(score, 4),
        "year": candidate.year,
    }


def _load_title_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Impossibile leggere la cache titoli {path}: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("entries"), dict):
        entries = data["entries"]
    elif isinstance(data, dict):
        entries = data
    else:
        raise ValueError(f"Formato non valido nella cache titoli: {path}")
    cache: dict[str, dict[str, Any]] = {}
    for key, entry in entries.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            raise ValueError(f"Formato non valido nella cache titoli: {path}")
        isbn = entry.get("isbn")
        if isbn is not None and _normalize_isbn(str(isbn)) is None:
            raise ValueError(f"ISBN non valido nella cache titoli: {path}")
        cache[key] = entry
    return cache


def _save_title_cache(path: Path, cache: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(
                {"version": 1, "entries": cache},
                temporary_file,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            temporary_file.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
