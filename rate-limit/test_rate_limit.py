from __future__ import annotations

import pytest

from rate_limit import AdaptiveDelay


class FakeRng:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def uniform(self, a: float, b: float) -> float:
        return self.value


def test_first_wait_is_zero_and_other_waits_sleep():
    slept: list[float] = []
    delay = AdaptiveDelay(
        min_delay=0.5,
        max_delay=4.0,
        jitter=0.1,
        sleep=slept.append,
        rng=FakeRng(0.05),
    )

    assert delay.wait() == 0.0
    assert slept == []
    assert delay.wait() == 0.55
    assert slept == [0.55]


def test_slow_down_and_speed_up_respect_bounds():
    delay = AdaptiveDelay(min_delay=0.5, max_delay=2.0, factor=2.0, recover=0.5)

    assert delay.slow_down() == 1.0
    assert delay.slow_down() == 2.0
    assert delay.slow_down() == 2.0
    assert delay.speed_up() == 1.0
    assert delay.speed_up() == 0.5
    assert delay.speed_up() == 0.5


def test_invalid_arguments_are_rejected():
    with pytest.raises(ValueError):
        AdaptiveDelay(min_delay=-1)
    with pytest.raises(ValueError):
        AdaptiveDelay(min_delay=2, max_delay=1)
    with pytest.raises(ValueError):
        AdaptiveDelay(factor=1)
