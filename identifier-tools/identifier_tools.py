"""Identificatori bibliografici e commerciali (GTIN).

La forma canonica è EAN-13: gli ISBN-10 diventano ISBN-13, gli UPC-12 ricevono
il prefisso 0. Gli EAN-8 restano a 8 cifre perché non sono ISBN e non vanno
convertiti. Nessuna dipendenza esterna.
"""

from __future__ import annotations

import re

__all__ = [
    "find_isbn",
    "find_isbns",
    "identifier_kind",
    "isbn13_for_comparison",
    "normalize_identifier",
    "normalize_isbn",
    "same_identifier",
    "to_ean13",
]

_ISBN_SCAN = re.compile(r"(?<!\d)(?:97[89][-\s]?)?(?:\d[-\s]?){9}[\dXx](?!\d)")


def normalize_identifier(value: str) -> str | None:
    """Restituisce EAN-13/ISBN-13/EAN-8 canonico, oppure ``None``."""
    candidate = re.sub(r"[\s-]", "", value or "").upper()
    if not candidate:
        return None
    if len(candidate) == 10 and candidate.isalnum():
        converted = _isbn10_to_13(candidate)
        return converted if converted and _is_valid_gtin(converted) else None
    if len(candidate) == 12 and candidate.isdigit():
        converted = f"0{candidate}"
        return converted if _is_valid_gtin(converted) else None
    if len(candidate) in (8, 13) and candidate.isdigit():
        return candidate if _is_valid_gtin(candidate) else None
    return None


def normalize_isbn(value: str) -> str | None:
    """Conserva ISBN-10 e valida ISBN-13."""
    candidate = re.sub(r"[\s-]", "", value or "").upper()
    if len(candidate) == 10 and _is_valid_isbn10(candidate):
        return candidate
    if len(candidate) == 13 and candidate.isdigit() and _is_valid_gtin(candidate):
        return candidate
    return None


def find_isbns(value: str) -> list[str]:
    """Trova tutti gli ISBN validi in un testo, senza duplicati."""
    candidates = _ISBN_SCAN.findall(value or "")
    candidates.extend(re.findall(r"(?<!\d)97[89](?:[-\s]?\d){10}(?!\d)", value or ""))
    found: list[str] = []
    for candidate in candidates:
        normalized = normalize_isbn(candidate)
        if normalized and normalized not in found:
            found.append(normalized)
    return found


def find_isbn(value: str) -> str | None:
    found = find_isbns(value)
    return found[0] if found else None


def identifier_kind(value: str) -> str | None:
    normalized = normalize_identifier(value)
    if normalized is None:
        return None
    return "isbn" if normalized.startswith(("978", "979")) else "ean"


def same_identifier(first: str, second: str) -> bool:
    left = normalize_identifier(first)
    right = normalize_identifier(second)
    return left is not None and left == right


def to_ean13(value: str) -> str | None:
    """Forma canonica EAN-13 (EAN-8 restano a 8 cifre)."""
    return normalize_identifier(value)


def isbn13_for_comparison(value: str) -> str | None:
    """Forma ISBN-13 usata per confrontare un ISBN-10 con un ISBN-13."""
    normalized = normalize_isbn(value)
    if normalized is None:
        return None
    if len(normalized) == 13:
        return normalized
    return _isbn10_to_13(normalized)


def _isbn10_to_13(value: str) -> str | None:
    if not re.fullmatch(r"\d{9}[\dX]", value):
        return None
    if not _is_valid_isbn10(value):
        return None
    stem = f"978{value[:9]}"
    return f"{stem}{_gtin_check_digit(stem)}"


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
