from __future__ import annotations

import pytest

from paged_harvester import PagedHarvester


def test_collects_items_across_pages_and_deduplicates():
    pages = {
        1: [{"id": 1}, {"id": 2}, {"id": 2}],
        2: [{"id": 2}, {"id": 3}],
        3: [],
    }
    collected: list[int] = []
    seen_pages: list[tuple[int, int]] = []

    stats = PagedHarvester(
        lambda page: pages.get(page, []),
        key=lambda item: item["id"],
        on_item=lambda item: collected.append(item["id"]) or True,
        on_page=lambda page, items: seen_pages.append((page, len(items))),
    ).run()

    assert collected == [1, 2, 3]
    assert stats.pages_fetched == 3
    assert stats.items_seen == 5
    assert stats.new_items == 3
    assert stats.duplicates == 2
    assert stats.stopped_reason == "empty_page"
    assert seen_pages == [(1, 3), (2, 2), (3, 0)]


def test_respects_limit_and_rejected_callback():
    pages = {1: [1, 2, 3, 4], 2: [5, 6]}
    collected: list[int] = []

    stats = PagedHarvester(
        lambda page: pages.get(page, []),
        on_item=lambda item: (collected.append(item), item % 2 == 0)[1],
        limit=2,
    ).run()

    assert collected == [1, 2, 3, 4]
    assert stats.new_items == 2
    assert stats.rejected == 2
    assert stats.stopped_reason == "limit"


def test_stops_on_repeated_page_and_on_fetch_failure():
    repeated = PagedHarvester(lambda page: [1, 2]).run()
    assert repeated.stopped_reason == "repeated_page"
    assert repeated.new_items == 2
    assert repeated.duplicates == 0

    failed = PagedHarvester(lambda page: None).run()
    assert failed.stopped_reason == "fetch_failed"
    assert failed.pages_fetched == 0


def test_max_pages_and_throttle_between_pages():
    throttle_calls: list[int] = []

    stats = PagedHarvester(
        lambda page: [page],
        max_pages=3,
        throttle=lambda: throttle_calls.append(1),
    ).run()

    assert stats.pages_fetched == 3
    assert stats.new_items == 3
    assert stats.stopped_reason == "max_pages"
    assert len(throttle_calls) == 2


def test_handles_keyboard_interrupt_and_invalid_arguments():
    def interrupting(page: int):
        raise KeyboardInterrupt

    stats = PagedHarvester(interrupting).run()
    assert stats.interrupted is True
    assert stats.stopped_reason == "interrupted"

    with pytest.raises(ValueError):
        PagedHarvester(lambda page: [], max_pages=-1)
    with pytest.raises(ValueError):
        PagedHarvester(lambda page: [], start_page=0)


def test_should_stop_predicate_receives_page_items_and_new_count():
    calls: list[tuple[int, int, int]] = []

    def should_stop(page, items, page_new):
        calls.append((page, len(items), page_new))
        return page == 2

    stats = PagedHarvester(
        lambda page: [f"a{page}"],
        should_stop=should_stop,
    ).run()

    assert stats.stopped_reason == "should_stop"
    assert calls == [(1, 1, 1), (2, 1, 1)]
