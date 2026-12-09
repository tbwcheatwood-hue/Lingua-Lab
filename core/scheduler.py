"""Swappable review scheduling with Again / Hard / Good / Easy.

The preferred scheduler is FSRS from the maintained ``fsrs`` package. When that
package is not installed (for example in the Debian package, which cannot add
pip dependencies) the app uses its own SM-2 implementation and says so in the
window. Both schedulers take an explicit ``now`` so tests control the clock.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import IntEnum
from typing import Protocol

DAY = 86_400.0
MINUTE = 60.0
DEFAULT_EASE = 2.5
MIN_EASE = 1.3
AGAIN_MINUTES = 10.0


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
    """Everything a scheduler needs to know about one card."""

    step: int = 0
    interval: float = 0.0
    ease: float = DEFAULT_EASE
    lapses: int = 0
    reps: int = 0
    due: int = 0
    last_review: int = 0
    stability: float = 0.0
    difficulty: float = 0.0
    raw: dict | None = None

    @classmethod
    def from_dict(cls, record: dict | None) -> CardState:
        record = record or {}
        return cls(
            step=int(record.get("step", 0)),
            interval=float(record.get("interval", 0.0)),
            ease=max(MIN_EASE, float(record.get("ease", DEFAULT_EASE))),
            lapses=int(record.get("lapses", 0)),
            reps=int(record.get("reps", 0)),
            due=int(record.get("due", 0)),
            last_review=int(record.get("last_review", 0)),
            stability=float(record.get("stability", 0.0)),
            difficulty=float(record.get("difficulty", 0.0)),
            raw=record.get("raw") if isinstance(record.get("raw"), dict) else None,
        )

    def to_dict(self) -> dict:
        return {
            "step": self.step,
            "interval": self.interval,
            "ease": self.ease,
            "lapses": self.lapses,
            "reps": self.reps,
            "due": self.due,
            "last_review": self.last_review,
            "stability": self.stability,
            "difficulty": self.difficulty,
            "raw": self.raw,
        }


class Scheduler(Protocol):
    """A scheduler maps (state, rating, time) to the next state."""

    name: str

    def rate(self, state: CardState, rating: Rating, now: float) -> CardState:
        ...


class SchedulerUnavailable(RuntimeError):
    """The requested scheduler cannot run on this system."""


class SM2Scheduler:
    """SuperMemo 2 with the four answers mapped to SM-2 qualities.

    Again resets the card to a ten-minute step. Hard, Good and Easy reuse the
    SM-2 ease update (qualities 3, 4 and 5). The first successful review of a
    card is one day, except Easy at four days.
    """

    name = "SM-2"

    def rate(self, state: CardState, rating: Rating, now: float) -> CardState:
        ease = state.ease or DEFAULT_EASE
        if rating == Rating.AGAIN:
            interval = AGAIN_MINUTES / (DAY / MINUTE)  # 10 minutes, in days
            return CardState(
                step=0,
                interval=interval,
                ease=ease,
                lapses=state.lapses + 1,
                reps=state.reps + 1,
                due=int(now + AGAIN_MINUTES * MINUTE),
                last_review=int(now),
                stability=state.stability,
                difficulty=state.difficulty,
                raw=state.raw,
            )
        if state.reps == 0 or state.last_review == 0:
            interval = 4.0 if rating == Rating.EASY else 1.0
            step = 1
        else:
            base = max(state.interval, 1.0)
            factor = {Rating.HARD: 1.2, Rating.GOOD: ease, Rating.EASY: ease * 1.3}[rating]
            interval = max(1.0, base * factor)
            step = state.step + 1
        quality = {Rating.HARD: 3, Rating.GOOD: 4, Rating.EASY: 5}[rating]
        ease = ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
        ease = max(MIN_EASE, ease)
        return CardState(
            step=step,
            interval=interval,
            ease=ease,
            lapses=state.lapses,
            reps=state.reps + 1,
            due=int(round(now + interval * DAY)),
            last_review=int(now),
            stability=interval,
            difficulty=state.difficulty,
            raw=state.raw,
        )


def fsrs_available() -> bool:
    try:
        import fsrs  # noqa: F401
    except Exception:  # noqa: BLE001 - any import problem means unavailable
        return False
    return True


def fsrs_version() -> str | None:
    try:
        from importlib.metadata import version

        return version("fsrs")
    except Exception:  # noqa: BLE001 - source checkouts may not have metadata
        return None


class FSRSScheduler:
    """FSRS-6 through the maintained ``fsrs`` package."""

    def __init__(self, desired_retention: float = 0.9) -> None:
        try:
            from fsrs import Scheduler as FSRSSchedulerImpl
        except Exception as exc:  # noqa: BLE001
            raise SchedulerUnavailable("The fsrs package is not installed.") from exc
        self._impl = FSRSSchedulerImpl(desired_retention=desired_retention, enable_fuzzing=False)
        found = fsrs_version()
        self.name = f"FSRS (fsrs {found})" if found else "FSRS"

    def rate(self, state: CardState, rating: Rating, now: float) -> CardState:
        from fsrs import Card, State
        from fsrs import Rating as FsrsRating

        if state.raw:
            card = Card.from_dict(state.raw)
        elif state.reps > 0 or state.interval > 0:
            # Keep the saved schedule when moving from SM-2 or the v0.1 ladder
            # to FSRS. Without this seed FSRS treats the card as brand new and
            # pulls a card due tomorrow back to a ten-minute learning step.
            interval = max(1.0, state.interval or 1.0)
            due = int(state.due or now)
            last = int(state.last_review or (due - interval * DAY))
            card = Card(
                state=State.Review,
                step=state.step,
                stability=state.stability or interval,
                difficulty=state.difficulty or 5.0,
                due=datetime.fromtimestamp(due, tz=timezone.utc),
                last_review=datetime.fromtimestamp(last, tz=timezone.utc),
            )
        else:
            card = Card()
        reviewed, _log = self._impl.review_card(
            card,
            FsrsRating(int(rating)),
            datetime.fromtimestamp(int(now), tz=timezone.utc),
        )
        due = int(reviewed.due.timestamp())
        return CardState(
            step=int(getattr(reviewed, "step", 0) or 0),
            interval=max(0.0, (due - now) / DAY),
            ease=state.ease,
            lapses=state.lapses + (1 if rating == Rating.AGAIN else 0),
            reps=state.reps + 1,
            due=due,
            last_review=int(now),
            stability=float(reviewed.stability or 0),
            difficulty=float(reviewed.difficulty or 0),
            raw=reviewed.to_dict(),
        )


def scheduler_status() -> dict:
    """Describe the schedulers available on this machine."""
    if fsrs_available():
        found = fsrs_version()
        return {"available": "fsrs", "name": f"FSRS{' (' + found + ')' if found else ''}", "reason": ""}
    return {
        "available": "sm2",
        "name": SM2Scheduler.name,
        "reason": "The optional fsrs package is not installed, so SM-2 schedules reviews.",
    }


def select_scheduler(preference: str = "auto") -> Scheduler:
    """Return the requested scheduler, or the best available one."""
    preference = (preference or "auto").lower()
    if preference == "sm2":
        return SM2Scheduler()
    if preference in ("auto", "fsrs"):
        try:
            return FSRSScheduler()
        except SchedulerUnavailable:
            if preference == "fsrs":
                raise
    return SM2Scheduler()


def clock() -> float:
    """Default clock. Tests inject their own callable."""
    return time.time()
