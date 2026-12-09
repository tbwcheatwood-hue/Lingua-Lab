"""The window and the companion server write at the same time."""
from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

from core.storage import Storage


def _state(index: int) -> dict:
    return {"step": 0, "interval": 1.0, "ease": 2.5, "lapses": 0, "reps": 1, "due": 1_700_000_000 + index}


def test_threads_get_their_own_connection_and_write_together(tmp_path):
    database = Storage(tmp_path / "shared.db")
    seen: dict[str, int] = {}
    barrier = threading.Barrier(3)
    errors: list[BaseException] = []

    def writer(name: str) -> None:
        try:
            seen[name] = id(database.conn)
            barrier.wait(timeout=10)
            for index in range(25):
                database.record_review(
                    card_id=f"{name}-{index}",
                    deck_id="imported",
                    language="Spanish (Latin America)",
                    rating=3,
                    reviewed_at=1_700_000_000 + index,
                    scheduler="SM-2",
                    before=None,
                    after=_state(index),
                    source=name,
                )
                database.set_setting(f"{name}-{index}", index)
        except BaseException as exc:  # surfaced below with its traceback
            errors.append(exc)

    def reader() -> None:
        try:
            barrier.wait(timeout=10)
            for _ in range(40):
                database.states()
                database.known_count()
                database.streak()
        except BaseException as exc:
            errors.append(exc)

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(writer, "desktop"), pool.submit(writer, "phone"), pool.submit(reader)]
            for future in futures:
                future.result(timeout=30)

        assert not errors, errors
        assert len(set(seen.values())) == 2, "each writer must use its own connection"
        with sqlite3.connect(database.path) as raw:
            states = raw.execute("SELECT COUNT(*) FROM card_state").fetchone()[0]
            settings = raw.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'desktop-%' OR key LIKE 'phone-%'").fetchone()[0]
            events = raw.execute("SELECT COUNT(*) FROM review_events").fetchone()[0]
            sources = dict(raw.execute("SELECT source, COUNT(*) FROM review_events GROUP BY source"))
        assert states == 50
        assert settings == 50
        assert events == 50
        assert sources == {"desktop": 25, "phone": 25}
        assert database.integrity_check()
    finally:
        database.close()


def test_two_ratings_of_the_same_card_chain_their_state(tmp_path):
    database = Storage(tmp_path / "shared.db")
    barrier = threading.Barrier(2)

    def schedule(before: dict) -> dict:
        reps = int(before.get("reps", 0)) + 1
        return {"step": reps, "interval": 1.0, "ease": 2.5, "lapses": 0, "reps": reps,
                "due": 1_700_000_000 + reps * 100, "last_review": 1_699_999_000}

    def rate() -> None:
        barrier.wait(timeout=10)
        database.record_scheduled_review(
            card_id="same-card",
            deck_id="imported",
            language="Spanish (Latin America)",
            rating=3,
            reviewed_at=1_700_000_000,
            scheduler="SM-2",
            schedule=schedule,
        )

    try:
        threads = [threading.Thread(target=rate) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        events = database.events_for_card("same-card")
        state = database.card_state("same-card")
        assert len(events) == 2
        assert state["reps"] == 2
        assert [event["previous_due"] for event in events] == [0, 1_700_000_100]
        assert [event["next_due"] for event in events] == [1_700_000_100, 1_700_000_200]
    finally:
        database.close()


def test_a_thread_cannot_keep_a_transaction_open_for_another_thread(tmp_path):
    database = Storage(tmp_path / "shared.db")
    started = threading.Event()
    release = threading.Event()

    def slow_writer() -> None:
        with database.transaction() as cur:
            cur.execute("INSERT INTO settings (key, value, updated_at) VALUES ('slow', '1', 1)")
            started.set()
            release.wait(timeout=10)

    try:
        thread = threading.Thread(target=slow_writer)
        thread.start()
        assert started.wait(timeout=10)
        try:
            # A read on this thread's connection must not see or join the
            # uncommitted transaction that the other thread has open.
            assert database.get_setting("slow") is None
        finally:
            release.set()
            thread.join(timeout=10)
        assert database.get_setting("slow") == 1
        assert not thread.is_alive()
    finally:
        release.set()
        database.close()
