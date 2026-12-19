from __future__ import annotations

from decimal import Decimal

import pytest

from medimops import (
    CatalogItem,
    CatalogPage,
    MediaCategory,
    MedimopsCatalogClient,
    catalog_page_url,
    harvest_catalogs,
    parse_catalog_page,
    parse_product_page,
    select_catalogs,
)

CATALOG_HTML = """
<html>
  <body>
    <h1>1.234 Treffer für "test"</h1>
    <a href="/album-M0123ABC.html?ref=1">Album</a>
    <a href="https://www.medimops.de/film-M0456DEF.html#details">Film</a>
    <a href="/album-M0123ABC.html">Album duplicato</a>
    <div data-testid="pagination-container">
      <a href="?pgNr=0">1</a>
      <a href="?pgNr=9">10</a>
    </div>
  </body>
</html>
"""

PRODUCT_JSON_LD = """
<html><body>
<script type="application/ld+json">
{
  "@type": "Product",
  "name": "The Number of the Beast",
  "productID": "4006381333931",
  "brand": {"name": "Iron Maiden"},
  "offers": {"price": "9.99"}
}
</script>
</body></html>
"""

PRODUCT_FALLBACK = """
<html><body>
  <h1>Libro italiano</h1>
  <dl>
    <dt>ISBN / EAN</dt><dd>9788800000000</dd>
    <dt>Marke</dt><dd>Autore</dd>
  </dl>
  <div class="PriceBox_price__abc">5,79 €</div>
</body></html>
"""


def _item(code: str, category: MediaCategory, url: str) -> CatalogItem:
    return CatalogItem(
        code=code,
        asin_or_id=code[-4:],
        title=f"Titolo {code}",
        brand="",
        category=category,
        price=Decimal("29.99"),
        product_url=url,
    )


class FakeClient:
    def __init__(self, items: dict[str, CatalogItem], *, pages: int = 1) -> None:
        self.items = items
        self.pages = pages
        self.fetches = 0

    def fetch_catalog_page(self, search_url: str, page: int) -> CatalogPage:
        self.fetches += 1
        if page > self.pages:
            return CatalogPage(urls=[], last_page=self.pages)
        return CatalogPage(
            urls=list(self.items),
            last_page=self.pages,
            result_count=len(self.items),
        )

    def extract_item_from_product_page(
        self, product_url: str, category: MediaCategory
    ) -> CatalogItem | None:
        return self.items.get(product_url)


def test_catalog_page_url_uses_zero_based_pgnr():
    url = "https://www.medimops.de/filme-C0284266/?fcIsSearch=1"
    assert catalog_page_url(url, 1) == url
    assert catalog_page_url(url, 2) == url + "&pgNr=1"
    existing = "https://www.medimops.de/filme-C0284266/?pgNr=5"
    assert catalog_page_url(existing, 3) == (
        "https://www.medimops.de/filme-C0284266/?pgNr=2"
    )


def test_parse_catalog_page_extracts_unique_links_and_pagination():
    page = parse_catalog_page(CATALOG_HTML)

    assert page.urls == [
        "https://www.medimops.de/album-M0123ABC.html",
        "https://www.medimops.de/film-M0456DEF.html",
    ]
    assert page.result_count == 1234
    assert page.last_page == 10
    assert page.unavailable_fallback is False


def test_parse_product_page_reads_json_ld():
    item = parse_product_page(
        PRODUCT_JSON_LD,
        "https://www.medimops.de/album-M0123ABC.html",
        "music",
    )

    assert item is not None
    assert item.code == "4006381333931"
    assert item.title == "The Number of the Beast"
    assert item.brand == "Iron Maiden"
    assert item.price == Decimal("9.99")
    assert item.asin_or_id == "123ABC"


def test_parse_product_page_falls_back_to_details_table():
    item = parse_product_page(
        PRODUCT_FALLBACK,
        "https://www.medimops.de/libro-M0999XYZ.html",
        "books",
    )

    assert item is not None
    assert item.code == "9788800000000"
    assert item.title == "Libro italiano"
    assert item.brand == "Autore"
    assert item.price == Decimal("5.79")


def test_parse_product_page_returns_none_without_code():
    assert (
        parse_product_page(
            "<html><h1>Senza codice</h1></html>",
            "https://www.medimops.de/x-M01.html",
            "games",
        )
        is None
    )


def test_select_catalogs_by_index_category_and_market():
    assert [target.key for target in select_catalogs(None)] == [
        "games-switch",
        "games-ps5",
        "games-xbox",
        "music-iron-maiden",
        "music-cd-boxset",
        "vinyl-schallplatte",
        "movies-dvd",
        "movies-blu-ray-box",
        "books-italian",
        "books-bestseller",
    ]
    assert [
        target.key
        for target in select_catalogs(None, exclude_categories=("books",))
    ] == [
        "games-switch",
        "games-ps5",
        "games-xbox",
        "music-iron-maiden",
        "music-cd-boxset",
        "vinyl-schallplatte",
        "movies-dvd",
        "movies-blu-ray-box",
    ]
    assert [target.key for target in select_catalogs(["1,3"])] == [
        "games-switch",
        "games-xbox",
    ]
    assert [target.key for target in select_catalogs(["music"])] == [
        "music-iron-maiden",
        "music-cd-boxset",
        "vinyl-schallplatte",
    ]
    assert [target.key for target in select_catalogs(["dvd"])] == [
        "movies-dvd",
        "movies-blu-ray-box",
    ]


def test_select_catalogs_rejects_unknown_and_excluded_categories():
    with pytest.raises(ValueError, match="sconosciuto"):
        select_catalogs(["does-not-exist"])

    with pytest.raises(ValueError, match="escluso"):
        select_catalogs(["books"], exclude_categories=("books",))


def test_harvest_catalogs_respects_limit_and_deduplicates():
    target = select_catalogs(["games"])[0]
    items = {
        "https://example.test/a-M01.html": _item(
            "4006381333931", "games", "https://example.test/a-M01.html"
        ),
        "https://example.test/b-M02.html": _item(
            "5901234123457", "games", "https://example.test/b-M02.html"
        ),
    }
    accepted: list[str] = []

    def accept(catalog, item, identifier):
        accepted.append(identifier)
        return True

    outcome = harvest_catalogs(
        FakeClient(items),
        [target],
        accept,
        limit=1,
        batch_size=10,
    )

    assert outcome.stats.new_items == 1
    assert outcome.stats.duplicates == 0
    assert accepted == ["4006381333931"]
    assert outcome.catalogs[0].accepted == 1


def test_harvest_catalogs_counts_accept_callback_duplicates():
    target = select_catalogs(["games"])[0]
    url = "https://example.test/a-M01.html"
    client = FakeClient({url: _item("4006381333931", "games", url)})

    outcome = harvest_catalogs(
        client,
        [target],
        lambda catalog, item, identifier: False,
        limit=0,
        batch_size=10,
    )

    assert outcome.stats.new_items == 0
    assert outcome.stats.duplicates == 1


def test_harvest_catalogs_uses_injected_code_normalizer_and_prefix_filter():
    target = select_catalogs(["games"])[0]
    prefix_target = type(target)(
        key="only-97888",
        name="Solo prefisso 97888",
        category="books",
        market="books",
        search_url="https://example.test/catalogo",
        allowed_prefixes=("97888",),
    )
    url = "https://example.test/a-M01.html"
    items = {url: _item("4006381333931", "books", url)}
    seen: list[str] = []

    outcome = harvest_catalogs(
        FakeClient(items),
        [prefix_target],
        lambda catalog, item, identifier: seen.append(identifier) or True,
        batch_size=10,
        normalize_code=lambda code: f"X{code}",
    )

    assert outcome.stats.skipped_filter == 1
    assert seen == []

    outcome = harvest_catalogs(
        FakeClient(items),
        [prefix_target],
        lambda catalog, item, identifier: seen.append(identifier) or True,
        batch_size=10,
        normalize_code=lambda code: None,
    )
    assert outcome.stats.skipped_invalid == 1


def test_harvest_catalogs_survives_keyboard_interrupt():
    target = select_catalogs(["games"])[0]
    items = {
        "https://example.test/a-M01.html": _item(
            "4006381333931", "games", "https://example.test/a-M01.html"
        ),
        "https://example.test/b-M02.html": _item(
            "5901234123457", "games", "https://example.test/b-M02.html"
        ),
    }

    class InterruptingClient(FakeClient):
        def __init__(self, products):
            super().__init__(products)
            self.extracted = 0

        def extract_item_from_product_page(self, product_url, category):
            self.extracted += 1
            if self.extracted == 2:
                raise KeyboardInterrupt
            return super().extract_item_from_product_page(product_url, category)

    accepted: list[str] = []

    def accept(catalog, item, identifier):
        accepted.append(identifier)
        return True

    outcome = harvest_catalogs(
        InterruptingClient(items),
        [target],
        accept,
        limit=0,
        batch_size=10,
    )

    assert outcome.stats.interrupted is True
    assert outcome.stats.new_items == 1
    assert accepted == ["4006381333931"]


def test_client_rejects_invalid_delays():
    with pytest.raises(ValueError, match="Delay"):
        MedimopsCatalogClient(min_delay=2, max_delay=1, session=object())
