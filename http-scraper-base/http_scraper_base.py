"""Base HTTP per scraper di marketplace: sessione, ritardo, User-Agent, report."""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

from curl_cffi.requests import Session

__all__ = ["MarketplaceError", "MarketplaceScraper"]


class MarketplaceError(RuntimeError):
    """Errore di configurazione o risposta di un marketplace."""


class MarketplaceScraper(ABC):
    """Base per scraper HTTP con sessione ``curl_cffi`` iniettabile.

    ``request()`` aggiunge un ``User-Agent`` casuale (se non già presente),
    applica il ritardo tra richieste consecutive e usa un timeout di 20s.
    """

    user_agents = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    )

    def __init__(
        self,
        *,
        session: Session | None = None,
        delay_range: tuple[float, float] = (0.5, 1.0),
        sleep: Any = time.sleep,
        rng: Any = random,
        progress_callback: Callable[[str], None] | None = None,
    ) -> None:
        if delay_range[0] < 0 or delay_range[1] < delay_range[0]:
            raise ValueError("delay_range non valido")
        self.session = session or Session(impersonate="chrome")
        self.delay_range = delay_range
        self._sleep = sleep
        self._rng = rng
        self._has_requested = False
        self.progress_callback = progress_callback

    def report(self, message: str) -> None:
        if self.progress_callback is not None:
            self.progress_callback(message)

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        if self._has_requested:
            self._sleep(self._rng.uniform(*self.delay_range))
        self._has_requested = True
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("User-Agent", self._rng.choice(self.user_agents))
        return self.session.request(method, url, headers=headers, timeout=20, **kwargs)

    @abstractmethod
    def search(self, *args: Any, **kwargs: Any) -> list[Any]:
        """Restituisce annunci normalizzati."""
