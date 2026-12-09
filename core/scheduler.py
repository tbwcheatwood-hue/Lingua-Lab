"""Swappable review scheduling.

Phase 1 keeps the v0.1 interval ladder behind the same interface the later
FSRS/SM-2 schedulers use, so the UI never knows which scheduler is active.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol

DAY = 86_400
MINUTE = 60


class Rating(IntEnum):
    """The four review answers, in the order the UI shows them."""

    AGAIN = 1
    HARD = 2
    GOOD = 3
    EASY = 4


RATING_LABELS = {
    Rating.AGAIN: "Again",
    Rating.HARD: "Hard",
    Rating.GOOD: "Good",
    Rating.EASY: "Easy",
}


@dataclass
class CardState:
    """Everything the scheduler needs to know about one card."""

    step: int = 0
    interval: float = 0.0
    ease: float = 2.5
    lapses: int = 0
    reps: int = 0
    due: int = 0
    last_review: int = 0
    stability: float = 0.0
    difficulty: float = 0.0
    raw: dict | None = None


class Scheduler(Protocol):
    """A scheduler maps (state, rating, time) to the next state."""

    name: str

    def rate(self, state: CardState, rating: Rating, now: float) -> CardState:
        ...


class LadderScheduler:
    """The v0.1 ladder: known doubles the interval, a miss resets it."""

    name = "Ladder (v0.1)"

    def rate(self, state: CardState, rating: Rating, now: float) -> CardState:
        known = rating >= Rating.GOOD
        next_step = min(7, state.step + 1) if known else 0
        delay = (2 ** (next_step - 1) * DAY) if known else MISS_DELAY_FALLBACK
        return CardState(
            step=next_step,
            interval=delay,
            ease=state.ease,
            lapses=state.lapses + (0 if known else 1),
            reps=state.reps + 1,
            due=int(now + delay),
            last_review=int(now),
        )


# 10 minutes, matching the v0.1 miss delay.
MISS_DELAY_FALLBACK = 600


def clock() -> float:
    """Default clock. Tests inject their own callable."""
    return time.time()


def default_scheduler() -> Scheduler:
    return LadderScheduler()
