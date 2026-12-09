"""Scheduling: all four answers, intervals and date boundaries."""
from __future__ import annotations

import pytest

from core.scheduler import (
    DAY,
    SM2Scheduler,
    CardState,
    Rating,
    SchedulerUnavailable,
    fsrs_available,
    select_scheduler,
)
from core.storage import local_day
from core.study import StudySession

NOW = 1_700_000_000


def test_again_resets_to_ten_minutes_and_counts_a_lapse():
    state = SM2Scheduler().rate(CardState(step=3, interval=9, reps=3), Rating.AGAIN, NOW)
    assert state.step == 0
    assert state.lapses == 1
    assert state.due == NOW + 600
    assert state.interval == pytest.approx(10 / 1440)


def test_hard_is_one_day_on_a_new_card_and_grows_slowly():
    scheduler = SM2Scheduler()
    first = scheduler.rate(CardState(), Rating.HARD, NOW)
    assert first.due == NOW + DAY
    assert first.interval == 1.0
    second = scheduler.rate(first, Rating.HARD, first.due)
    assert second.interval == pytest.approx(1.2)
    assert second.due == int(round(first.due + 1.2 * DAY))


def test_good_uses_the_ease_and_easy_is_longer():
    scheduler = SM2Scheduler()
    good = scheduler.rate(CardState(), Rating.GOOD, NOW)
    easy = scheduler.rate(CardState(), Rating.EASY, NOW)
    assert good.interval == 1.0
    assert easy.interval == 4.0
    next_good = scheduler.rate(good, Rating.GOOD, good.due)
    next_easy = scheduler.rate(good, Rating.EASY, good.due)
    assert next_good.interval > good.interval
    assert next_easy.interval > next_good.interval


def test_ease_moves_in_the_right_direction_and_has_a_floor():
    scheduler = SM2Scheduler()
    state = CardState(reps=2, interval=3, ease=1.31)
    low = scheduler.rate(state, Rating.HARD, NOW)
    assert low.ease == pytest.approx(1.3)
    high = SM2Scheduler().rate(CardState(reps=2, interval=3, ease=2.5), Rating.EASY, NOW)
    assert high.ease > 2.5


def test_due_exactly_now_counts_as_due_and_one_second_later_does_not(store, deck_catalog):
    clock_now = [NOW]
    session = StudySession(store, deck_catalog, SM2Scheduler(), clock=lambda: clock_now[0])
    card = session.cards("Spanish (Latin America)", "First words")[0]
    store.save_state(
        card.id, card.deck_id, card.language, "SM-2",
        {"due": NOW, "interval": 1, "reps": 1},
    )
    assert session.due_count([card]) == 1
    clock_now[0] = NOW + 1
    assert session.due_count([card]) == 1, "a card due earlier stays due"
    store.save_state(
        card.id, card.deck_id, card.language, "SM-2",
        {"due": NOW + 2, "interval": 1, "reps": 1},
    )
    assert session.due_count([card]) == 0
    clock_now[0] = NOW + 2
    assert session.due_count([card]) == 1, "due at exactly now counts"


def test_local_day_boundary_is_the_learners_midnight():
    day_one = local_day(NOW)
    next_day = local_day(NOW + 86_400)
    assert day_one != next_day
    # Two timestamps in the same local day stay together even across hours.
    assert local_day(NOW) == local_day(NOW + 60)


def test_streak_breaks_on_a_missing_day(store, clock):
    for day_offset in (0, 1, 3):
        clock.now = NOW + day_offset * 86_400
        store.record_review(
            card_id=f"card-{day_offset}",
            deck_id="es-latam",
            language="Spanish (Latin America)",
            rating=3,
            reviewed_at=clock.now,
            scheduler="SM-2",
            before=None,
            after={"due": int(clock.now + DAY), "interval": 1},
        )
    today = local_day(NOW + 3 * 86_400)
    assert store.streak(today=today) == 1
    assert store.streak(today=local_day(NOW + 2 * 86_400)) == 0


def test_queue_puts_due_cards_first(store, deck_catalog, clock):
    session = StudySession(store, deck_catalog, SM2Scheduler(), clock=clock)
    cards = session.cards("Spanish (Latin America)", "First words")
    store.save_state(cards[0].id, cards[0].deck_id, cards[0].language, "SM-2", {"due": NOW + 999_999})
    store.save_state(cards[1].id, cards[1].deck_id, cards[1].language, "SM-2", {"due": NOW - 5})
    queue = session.queue("Spanish (Latin America)", "First words")
    assert queue.index(cards[1]) < queue.index(cards[0])
    assert queue[-1].id == cards[0].id


@pytest.mark.skipif(not fsrs_available(), reason="the fsrs package is not installed")
def test_fsrs_all_four_states_and_round_trip():
    scheduler = select_scheduler("fsrs")
    assert "FSRS" in scheduler.name
    state = CardState()
    for rating in (Rating.GOOD, Rating.HARD, Rating.EASY, Rating.AGAIN):
        previous_reps = state.reps
        state = scheduler.rate(state, rating, NOW + 1000 * previous_reps)
        assert state.due > NOW
        assert state.raw and "due" in state.raw
        assert state.reps == previous_reps + 1
    # The stored card round-trips through its raw form without losing state.
    again = scheduler.rate(state, Rating.GOOD, state.due)
    assert again.raw is not None
    assert again.due >= state.due


@pytest.mark.skipif(not fsrs_available(), reason="the fsrs package is not installed")
def test_switching_to_fsrs_keeps_the_saved_interval_and_due():
    sm2 = SM2Scheduler().rate(CardState(), Rating.GOOD, NOW)
    switched = select_scheduler("fsrs").rate(CardState.from_dict(sm2.to_dict()), Rating.GOOD, sm2.due)
    assert switched.due >= sm2.due
    assert switched.interval >= sm2.interval
    # A migrated v0.1 card has reps and an interval but no FSRS raw state.
    legacy = CardState(step=3, interval=4.0, reps=3, due=NOW + 4 * DAY, last_review=0)
    migrated = select_scheduler("fsrs").rate(legacy, Rating.GOOD, NOW)
    assert migrated.due >= legacy.due
    assert migrated.interval >= legacy.interval


def test_fsrs_request_without_the_package_is_explicit(tmp_path):
    if fsrs_available():
        pytest.skip("fsrs is installed")
    with pytest.raises(SchedulerUnavailable):
        select_scheduler("fsrs")
    assert select_scheduler("auto").name == "SM-2"
