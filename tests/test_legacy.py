"""Importing a v0.1 progress.json."""
from __future__ import annotations

import json

import pytest

from core.legacy import MARKER_KEY, LegacyError, import_v01


def write_profile(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def sample_profile():
    return {
        "language": "French",
        "level": "B1 · Intermediate",
        "engine": "Ollama",
        "servers": {"Ollama": {"address": "http://127.0.0.1:11434", "model": "local-model"}},
        "ai_replies": {"French": 4},
        "cards": {
            "French": {
                "First words": {
                    "Hello": {"step": 3, "due": 1_700_100_000},
                    "Thank you": {"step": 0, "due": 1_699_000_000},
                    "Not a card": {"step": 1, "due": 1},
                }
            }
        },
        "scores": {"French": {"First words": 5}},
    }


def test_import_keeps_schedules_scores_preferences_and_counters(tmp_path, store, deck_catalog, clock):
    path = write_profile(tmp_path / "progress.json", sample_profile())
    report = import_v01(store, deck_catalog, path, backup_directory=tmp_path / "backups", clock=clock)
    assert report.found and not report.already_imported
    assert report.imported_cards == 2
    assert report.skipped_cards == 1
    assert report.languages == ["French"]
    assert report.backup and report.backup.is_file()
    assert path.exists(), "the original profile must stay in place"

    state = store.card_state("fr-first-words-01")
    assert state["due"] == 1_700_100_000
    assert state["step"] == 3
    assert state["reps"] == 3
    assert state["scheduler"] == "legacy-ladder"

    assert store.get_setting("level") == "B1 · Intermediate"
    assert store.get_setting("language") == "French"
    assert store.get_setting("providers")["Ollama"]["model"] == "local-model"
    assert store.counter("ai_replies:French") == 4
    assert store.quiz_best("French", "First words") == 5
    attempts = store.quiz_scores("French")[("French", "First words")]["attempts"]
    assert attempts == 0, "attempt counts must not be invented"


def test_import_does_not_fabricate_history_or_a_streak(tmp_path, store, deck_catalog, clock):
    path = write_profile(tmp_path / "progress.json", sample_profile())
    import_v01(store, deck_catalog, path, backup_directory=tmp_path / "b", clock=clock)
    assert store.review_count() == 0
    assert store.streak() == 0
    assert store.review_events() == []


def test_second_import_is_a_no_op(tmp_path, store, deck_catalog, clock):
    path = write_profile(tmp_path / "progress.json", sample_profile())
    first = import_v01(store, deck_catalog, path, backup_directory=tmp_path / "b", clock=clock)
    second = import_v01(store, deck_catalog, path, backup_directory=tmp_path / "b", clock=clock)
    assert second.already_imported
    assert second.imported_cards == first.imported_cards
    assert len(list((tmp_path / "b").glob("*.json"))) == 1
    marker = store.get_setting(MARKER_KEY)
    assert marker["cards"] == 2 and marker["sha256"]


def test_existing_settings_win_over_the_import(tmp_path, store, deck_catalog, clock):
    store.set_setting("level", "C1 · Advanced")
    path = write_profile(tmp_path / "progress.json", sample_profile())
    import_v01(store, deck_catalog, path, backup_directory=tmp_path / "b", clock=clock)
    assert store.get_setting("level") == "C1 · Advanced"


def test_missing_file_is_not_an_error(tmp_path, store, deck_catalog):
    report = import_v01(store, deck_catalog, tmp_path / "absent.json")
    assert report.found is False and report.imported_cards == 0


def test_broken_json_is_a_clear_error(tmp_path, store, deck_catalog):
    path = tmp_path / "progress.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(LegacyError):
        import_v01(store, deck_catalog, path)


def test_non_object_cards_and_scores_are_clear_errors(tmp_path, store, deck_catalog):
    for payload in ({"cards": [1]}, {"scores": [1]}):
        path = write_profile(tmp_path / "progress.json", payload)
        with pytest.raises(LegacyError):
            import_v01(store, deck_catalog, path)


def test_old_interval_ladder_is_kept(tmp_path, store, deck_catalog, clock):
    # A step of 3 in v0.1 means a 4-day interval; the import keeps both.
    path = write_profile(
        tmp_path / "progress.json",
        {"cards": {"French": {"First words": {"Hello": {"step": 3, "due": 1_700_100_000}}}}},
    )
    import_v01(store, deck_catalog, path, backup_directory=tmp_path / "b", clock=clock)
    state = store.card_state("fr-first-words-01")
    assert state["interval"] == 4.0
    assert state["due"] == 1_700_100_000
