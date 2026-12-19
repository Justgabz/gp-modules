from __future__ import annotations

from identifier_tools import (
    find_isbn,
    find_isbns,
    identifier_kind,
    isbn13_for_comparison,
    normalize_identifier,
    normalize_isbn,
    same_identifier,
    to_ean13,
)

ISBN13 = "9780306406157"
ISBN10 = "0306406152"
EAN8 = "96385074"
UPC12 = "036000291452"


def test_normalize_identifier_converts_isbn10_to_isbn13():
    assert normalize_identifier(ISBN10) == ISBN13
    assert normalize_identifier(ISBN13) == ISBN13


def test_normalize_identifier_prefixes_upc12():
    assert normalize_identifier(UPC12) == "0036000291452"


def test_normalize_identifier_keeps_valid_ean8():
    assert normalize_identifier(EAN8) == EAN8


def test_normalize_identifier_accepts_separators_and_rejects_checksum_errors():
    assert normalize_identifier("978-0-306-40615-7") == ISBN13
    assert normalize_identifier("9780306406158") is None
    assert normalize_identifier("") is None
    assert normalize_identifier("not-an-isbn") is None


def test_normalize_isbn_keeps_isbn10_and_validates_isbn13():
    assert normalize_isbn(ISBN10) == ISBN10
    assert normalize_isbn(ISBN13) == ISBN13
    assert normalize_isbn("9780306406158") is None


def test_find_isbns_deduplicates_and_preserves_order():
    text = f"Primo {ISBN13}, poi {ISBN10} e di nuovo {ISBN13}."
    assert find_isbns(text) == [ISBN13, ISBN10]
    assert find_isbn(text) == ISBN13
    assert find_isbn("nessun codice") is None


def test_isbn13_for_comparison_matches_isbn10_and_isbn13():
    assert isbn13_for_comparison(ISBN10) == ISBN13
    assert isbn13_for_comparison(ISBN13) == ISBN13
    assert isbn13_for_comparison("invalid") is None


def test_identifier_kind_distinguishes_isbn_and_ean():
    assert identifier_kind(ISBN13) == "isbn"
    assert identifier_kind("96385074") == "ean"
    assert identifier_kind("invalid") is None


def test_same_identifier_compares_normalized_forms():
    assert same_identifier(ISBN10, ISBN13)
    assert same_identifier("978-0-306-40615-7", ISBN13)
    assert not same_identifier(ISBN13, "9780131103627")
    assert not same_identifier("invalid", "invalid")


def test_to_ean13_returns_canonical_form():
    assert to_ean13(ISBN10) == ISBN13
    assert to_ean13(EAN8) == EAN8
    assert to_ean13("invalid") is None
