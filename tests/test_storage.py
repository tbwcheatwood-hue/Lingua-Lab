"""SQLite creation, migrations, transactions and statistics."""
from __future__ import annotations

import os
import sqlite3
import stat

import pytest

from core.scheduler import DAY
from core.storage import (
    BASE_SCHEMA,
    MIGRATIONS,
    SCHEMA_VERSION,
    MigrationError,
    Storage,
    is_secret_key,
    local_day,
)

NOW = 1_700_000_000


def test_database_is_created_with_the_current_schema(tmp_path):
    database = Storage(tmp_path / "new.db")
    try:
        assert database.path.exists()
        assert [item["version"] for item in database.schema_versions()] == [version for version, _, _ in MIGRATIONS]
        assert database.integrity_check()
        with sqlite3.connect(database.path) as raw:
            tables = {row[0] for row in raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"card_state", "review_events", "quiz_scores", "settings", "imported_cards", "word_status", "texts", "media"} <= tables
        assert database.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert database.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        database.close()


def test_migrate_twice_is_a_no_op(tmp_path):
    database = Storage(tmp_path / "new.db")
    try:
        before = database.schema_versions()
        database.migrate()
        database.migrate()
        assert database.schema_versions() == before
        assert len(database.schema_versions()) == len(MIGRATIONS)
    finally:
        database.close()


def test_a_broken_migration_rolls_back_completely(tmp_path):
    migrations = [
        (1, "initial", BASE_SCHEMA),
        (2, "broken", [
            "CREATE TABLE should_not_survive (id INTEGER PRIMARY KEY)",
            "NOT VALID SQL AT ALL",
        ]),
    ]
    with pytest.raises(MigrationError):
        Storage(tmp_path / "broken.db", migrations=migrations)
    with sqlite3.connect(tmp_path / "broken.db") as raw:
        tables = {row[0] for row in raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        versions = [row[0] for row in raw.execute("SELECT version FROM schema_migrations")]
    assert "should_not_survive" not in tables
    assert versions == [1]


def test_a_failed_settings_write_leaves_no_partial_rows(store):
    store.set_setting("language", "French")
    with pytest.raises(ValueError):
        store.set_settings({"level": "B1 · Intermediate", "api_token": "secret"})
    assert store.get_setting("language") == "French"
    assert store.get_setting("level") is None
    assert is_secret_key("api_token") and is_secret_key("transcript_log")


def test_review_event_and_card_state_commit_together(store, clock):
    before = {"due": NOW - DAY, "interval": 1, "reps": 1, "last_review": NOW - DAY}
    store.record_review(
        card_id="es-latam-first-words-01",
        deck_id="es-latam",
        language="Spanish (Latin America)",
        rating=3,
        reviewed_at=clock.now,
        scheduler="SM-2",
        before=before,
        after={"due": int(clock.now + DAY), "interval": 1, "reps": 2, "step": 2},
    )
    state = store.card_state("es-latam-first-words-01")
    assert state["reps"] == 2
    events = store.events_for_card("es-latam-first-words-01")
    assert len(events) == 1
    assert events[0]["next_due"] == int(clock.now + DAY)
    assert events[0]["local_day"] == local_day(clock.now)


def test_quiz_keeps_the_best_score_and_counts_attempts(store):
    assert store.quiz_best("German", "First words") is None
    assert store.record_quiz("German", "First words", 4, 6) == 4
    assert store.record_quiz("German", "First words", 2, 6) == 4
    assert store.record_quiz("German", "First words", 6, 6) == 6
    row = store.quiz_scores("German")[("German", "First words")]
    assert row["best"] == 6
    assert row["attempts"] == 3


def test_accuracy_weakest_cards_and_daily_counts(store, clock):
    cards = ["a", "b"]
    for index, rating in enumerate((1, 1, 3, 4, 2)):
        clock.now = NOW + index * 60
        store.record_review(
            card_id=cards[index % 2],
            deck_id="es-latam",
            language="Spanish (Latin America)",
            rating=rating,
            reviewed_at=clock.now,
            scheduler="SM-2",
            before=None,
            after={"due": int(clock.now + DAY), "interval": 1},
        )
    assert store.accuracy() == pytest.approx(3 / 5)
    weakest = store.weakest_cards(limit=2)
    assert weakest[0]["accuracy"] <= weakest[-1]["accuracy"]
    assert store.reviewed_today(today=local_day(NOW)) == 5
    assert store.daily_counts(days=2)[-1]["reviews"] == 5


def test_streak_counts_yesterday_when_today_has_no_review(store, clock):
    yesterday = NOW - 86_400
    store.record_review(
        card_id="x", deck_id="es-latam", language="Spanish (Latin America)", rating=3,
        reviewed_at=yesterday, scheduler="SM-2", before=None, after={"due": NOW, "interval": 1},
    )
    assert store.streak(today=local_day(NOW)) == 1


def test_word_status_round_trip_and_counts(store):
    assert store.word_status("Spanish (Latin America)", "Café") == "unknown"
    assert store.set_word_status("Spanish (Latin America)", "Café", "known") == "known"
    assert store.word_status("Spanish (Latin America)", "café") == "known"
    assert store.set_word_status("Spanish (Latin America)", "café", "learning") == "learning"
    assert store.known_count() == 0
    store.set_word_status("Spanish (Latin America)", "hola", "known")
    assert store.known_count("Spanish (Latin America)") == 1
    assert store.known_count("German") == 0
    assert store.weakest_word_ids("Spanish (Latin America)", limit=2) == ["café", "hola"]
    with pytest.raises(ValueError):
        store.set_word_status("Spanish (Latin America)", "hola", "mastered")
    with pytest.raises(ValueError):
        store.set_word_status("Spanish (Latin America)", "  ", "known")


def test_reader_texts_and_media_positions(store):
    text_id = store.add_text("Café story", "Hola, quiero un café.", kind="text")
    assert store.text(text_id)["title"] == "Café story"
    store.set_text_position(text_id, 12)
    assert store.text(text_id)["position"] == 12
    assert [item["id"] for item in store.texts()] == [text_id]
    store.delete_text(text_id)
    assert store.texts() == []
    media_id = store.add_media("/tmp/clip.mp4", "Clip", "/tmp/clip.srt")
    store.set_media_position(media_id, 3)
    assert store.media_files()[0]["position"] == 3


def test_new_data_directory_and_database_are_private(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX permissions are not meaningful on Windows")
    old = os.umask(0o022)
    try:
        database = Storage(tmp_path / "private" / "study.db")
        database.close()
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "private").stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "private" / "study.db").stat().st_mode) == 0o600


def test_snapshot_is_a_consistent_copy(tmp_path, store, clock):
    store.set_setting("language", "Italian")
    copy = store.snapshot(tmp_path / "copy.db")
    other = Storage(copy)
    try:
        assert other.get_setting("language") == "Italian"
    finally:
        other.close()
