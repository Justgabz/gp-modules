"""Harvester generico paginato a callback.

Estrae elementi da una sorgente paginata qualsiasi: il chiamante fornisce
``fetch_page(page)``, una funzione ``key(item)`` per la deduplicazione e i
callback ``on_item`` / ``on_page``. Nessuna dipendenza da ISBN, database, file o
marketplace, nessuna dipendenza esterna.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = ["HarvestStats", "PagedHarvester"]

Fetcher = Callable[[int], Sequence[Any] | None]
KeyFunc = Callable[[Any], Hashable]
ItemCallback = Callable[[Any], bool | None]
PageCallback = Callable[[int, Sequence[Any]], None]
StopPredicate = Callable[[int, Sequence[Any], int], bool]
ProgressCallback = Callable[[str], None]


@dataclass
class HarvestStats:
    pages_fetched: int = 0
    items_seen: int = 0
    new_items: int = 0
    duplicates: int = 0
    rejected: int = 0
    elapsed: float = 0.0
    interrupted: bool = False
    stopped_reason: str | None = None


def _default_key(item: Any) -> Hashable:
    try:
        hash(item)
    except TypeError:
        return repr(item)
    return item


class PagedHarvester:
    """Itera pagine di risultati con deduplica, limiti e callback.

    - ``fetch_page(page) -> Sequence | None``: ``None`` = pagina non leggibile
      (stop con ``stopped_reason = "fetch_failed"``); sequenza vuota = fine
      delle pagine (``"empty_page"``).
    - ``key(item)``: chiave di deduplicazione (default: l'elemento stesso, con
      fallback ``repr`` per oggetti non hashable).
    - ``on_item(item)``: callback di elaborazione; se restituisce
      esplicitamente ``False`` l'elemento viene conteggiato in ``rejected``.
    - ``on_page(page, items)``: chiamata per ogni pagina letta.
    - ``throttle()``: chiamata prima di ogni pagina dopo la prima (es.
      ``AdaptiveDelay.wait``).
    - ``max_pages`` (0 = illimitato), ``limit`` (0 = illimitato, sui nuovi
      elementi), ``start_page`` (default 1), ``stop_on_repeated_page`` (stop se
      una pagina ripete esattamente le stesse chiavi).
    - ``should_stop(page, items, page_new_items)``: stop personalizzato.
    - ``progress(message)``: log testuale.
    - Ctrl+C: interrompe, imposta ``interrupted`` e restituisce le statistiche.
    """

    def __init__(
        self,
        fetch_page: Fetcher,
        *,
        key: KeyFunc | None = None,
        on_item: ItemCallback | None = None,
        on_page: PageCallback | None = None,
        max_pages: int = 0,
        limit: int = 0,
        start_page: int = 1,
        throttle: Callable[[], Any] | None = None,
        should_stop: StopPredicate | None = None,
        stop_on_repeated_page: bool = True,
        progress: ProgressCallback | None = None,
    ) -> None:
        if max_pages < 0:
            raise ValueError("max_pages non può essere negativo")
        if limit < 0:
            raise ValueError("limit non può essere negativo")
        if start_page < 1:
            raise ValueError("start_page deve essere almeno 1")
        self.fetch_page = fetch_page
        self.key = key or _default_key
        self.on_item = on_item
        self.on_page = on_page
        self.max_pages = max_pages
        self.limit = limit
        self.start_page = start_page
        self.throttle = throttle
        self.should_stop = should_stop
        self.stop_on_repeated_page = stop_on_repeated_page
        self._progress = progress

    def _emit(self, message: str) -> None:
        if self._progress is not None:
            self._progress(message)

    def run(self) -> HarvestStats:
        stats = HarvestStats()
        started_at = time.monotonic()
        seen_keys: set[Hashable] = set()
        seen_pages: set[tuple[Hashable, ...]] = set()
        page = self.start_page

        try:
            while True:
                if self.max_pages and stats.pages_fetched >= self.max_pages:
                    stats.stopped_reason = "max_pages"
                    break
                if self.limit and stats.new_items >= self.limit:
                    stats.stopped_reason = "limit"
                    break

                if stats.pages_fetched and self.throttle is not None:
                    self.throttle()

                self._emit(f"[*] Pagina {page}")
                items = self.fetch_page(page)
                if items is None:
                    stats.stopped_reason = "fetch_failed"
                    break
                items = list(items)

                stats.pages_fetched += 1
                if self.on_page is not None:
                    self.on_page(page, items)

                if not items:
                    stats.stopped_reason = "empty_page"
                    break

                keys = tuple(self.key(item) for item in items)
                if self.stop_on_repeated_page and keys in seen_pages:
                    stats.stopped_reason = "repeated_page"
                    break
                seen_pages.add(keys)

                page_new = 0
                for item, item_key in zip(items, keys):
                    stats.items_seen += 1
                    if item_key in seen_keys:
                        stats.duplicates += 1
                        continue
                    seen_keys.add(item_key)

                    if self.on_item is not None and self.on_item(item) is False:
                        stats.rejected += 1
                        continue

                    stats.new_items += 1
                    page_new += 1
                    if self.limit and stats.new_items >= self.limit:
                        break

                if self.should_stop is not None and self.should_stop(
                    page, items, page_new
                ):
                    stats.stopped_reason = "should_stop"
                    break
                if self.limit and stats.new_items >= self.limit:
                    stats.stopped_reason = "limit"
                    break

                page += 1

        except KeyboardInterrupt:
            stats.interrupted = True
            stats.stopped_reason = "interrupted"
            self._emit("[!] Interruzione richiesta: mi fermo.")

        stats.elapsed = time.monotonic() - started_at
        return stats
