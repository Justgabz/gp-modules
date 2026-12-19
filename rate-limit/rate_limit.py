"""Throttle adattivo senza dipendenze per client di rete."""

from __future__ import annotations

import random
import time
from typing import Any

__all__ = ["AdaptiveDelay"]


class AdaptiveDelay:
    """Ritardo adattivo: cresce dopo un errore, cala dopo un successo.

    Il primo ``wait()`` non dorme. ``sleep`` e ``rng`` sono iniettabili per i
    test offline.
    """

    def __init__(
        self,
        min_delay: float = 0.2,
        max_delay: float = 10.0,
        *,
        factor: float = 2.0,
        recover: float = 0.9,
        jitter: float = 0.1,
        sleep: Any = time.sleep,
        rng: Any = random,
    ) -> None:
        if min_delay < 0:
            raise ValueError("min_delay non può essere negativo")
        if max_delay < min_delay:
            raise ValueError("max_delay deve essere >= min_delay")
        if factor <= 1:
            raise ValueError("factor deve essere > 1")
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.factor = factor
        self.recover = recover
        self.jitter = jitter
        self.current = min_delay
        self._sleep = sleep
        self._rng = rng
        self._started = False

    def wait(self) -> float:
        if not self._started:
            self._started = True
            return 0.0
        delay = self.current + self._rng.uniform(0, self.jitter)
        self._sleep(delay)
        return delay

    def slow_down(self) -> float:
        self.current = min(self.max_delay, max(self.min_delay, self.current * self.factor))
        return self.current

    def speed_up(self) -> float:
        self.current = max(self.min_delay, self.current * self.recover)
        return self.current
