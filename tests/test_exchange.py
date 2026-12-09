"""CSV and Anki import, previews, exports and backup round trips."""
from __future__ import annotations

import json
import pathlib
import sqlite3
import zipfile

import pytest

from core import exchange
from core.decks import load_deck_file
from core.exchange import (
    BackupError,
    ImportError,
    card_id_for,
    commit_import,
    create_backup,
    deck_json,
    inspect_backup,
    preview_apkg,
    preview_csv,
    progress_json,
)
from core.scheduler import Rating
from core.storage import Storage
from core.study import StudySession


def write_csv(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def make_apkg(path, notes, *, entry="collection.anki2", models=None, compress=False, extra_members=None):
    models = models or {
        "1": {
            "name": "Basic",
            "flds": [{"name": "Front", "ord": 0}, {"name": "Back", "ord": 1}],
            "tmpls": [{"qfmt": "{{Front}}", "afmt": "{{Back}}"}],
        }
    }
    database = path.parent / "collection.anki2"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE col (models TEXT)")
    connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, mid INTEGER, flds TEXT, tags TEXT)")
    connection.execute("INSERT INTO col VALUES (?)", (json.dumps(models),))
    for index, note in enumerate(notes, start=1):
        fields = "\x1f".join(note["fields"])
        connection.execute(
            "INSERT INTO notes VALUES (?, 1, ?, ?)", (index, fields, note.get("tags", ""))
        )
    connection.commit()
    connection.close()
    data = database.read_bytes()
    with zipfile.ZipFile(path, "w") as archive:
        if compress:
            zstandard = pytest.importorskip("zstandard")
            archive.writestr(entry, zstandard.ZstdCompressor().compress(data))
        else:
            archive.writestr(entry, data)
        for name, content in (extra_members or {}).items():
            archive.writestr(name, content)
    return path


# ---- CSV -------------------------------------------------------------------


def test_csv_header_mapping_and_preview_counts(tmp_path, deck_catalog):
    path = write_csv(tmp_path / "cards.csv", "Front;Back\nHello;Hola\nHello;Hola\n;broken\nBread;Pan\n")
    preview = preview_csv(path, existing=deck_catalog.cards("Spanish (Latin America)", "First words"))
    assert preview.kind == "csv"
    assert preview.mapping == {"front": "Front", "back": "Back"}
    assert (preview.total, preview.valid, preview.duplicates, preview.invalid) == (4, 1, 2, 1)
    assert preview.rows[0].status == "duplicate"  # Hello → Hola is already in the starter deck
    assert preview.rows[1].status == "duplicate"  # and again in the file


def test_csv_without_header_uses_the_first_two_columns(tmp_path):
    path = write_csv(tmp_path / "cards.csv", "pan,Pan\nagua,Agua\n")
    preview = preview_csv(path)
    assert preview.mapping == {"front": "0", "back": "1"}
    assert preview.valid == 2


def test_csv_manual_mapping_and_errors(tmp_path):
    path = write_csv(tmp_path / "cards.csv", "English,Spanish,Notes\nhouse,casa,f\n")
    preview = preview_csv(path, mapping={"front": "English", "back": "Spanish"})
    assert preview.valid == 1
    assert preview.rows[0].front == "house"
    with pytest.raises(ImportError):
        preview_csv(path, mapping={"front": "English"})
    with pytest.raises(ImportError):
        preview_csv(write_csv(tmp_path / "empty.csv", ""))


def test_csv_import_policy_skip_and_merge(tmp_path, store, deck_catalog):
    path = write_csv(tmp_path / "cards.csv", "Front,Back\nHello,Hola\nBread,Pan\n")
    preview = preview_csv(path, existing=deck_catalog.cards("Spanish (Latin America)", "First words"))
    result = commit_import(store, preview, "Spanish (Latin America)", "Imported", policy="skip")
    assert (result.added, result.skipped) == (1, 0)
    again = preview_csv(path)
    merged = commit_import(store, again, "Spanish (Latin America)", "Imported", policy="merge")
    assert merged.added == 1 and merged.skipped == 1
    assert store.import_log()[0]["policy"] == "merge"
    cards = store.imported_cards("Spanish (Latin America)")
    assert {item["back"] for item in cards} == {"Hola", "Pan"}


# ---- Anki ------------------------------------------------------------------


def test_apkg_plain_and_html_is_reduced_to_text(tmp_path):
    path = make_apkg(
        tmp_path / "deck.apkg",
        [
            {"fields": ["<b>Good morning</b>", "Buenos días"]},
            {"fields": ["<script>alert(1)</script>Good night", "<style>x</style>Buenas noches"]},
        ],
    )
    preview = preview_apkg(path)
    assert preview.total == 2
    assert [row.front for row in preview.rows] == ["Good morning", "Good night"]
    assert "\x1f" not in preview.rows[0].back
    assert "alert" not in preview.rows[1].front


@pytest.mark.skipif(
    __import__("importlib.util", fromlist=["find_spec"]).find_spec("zstandard") is None,
    reason="zstandard is not installed",
)
def test_apkg_zstd_variant(tmp_path):
    path = make_apkg(tmp_path / "deck.apkg", [{"fields": ["one", "uno"]}], entry="collection.anki21", compress=True)
    assert preview_apkg(path).valid == 1


def test_apkg_rejects_unsafe_paths_and_empty_archives(tmp_path):
    unsafe = make_apkg(tmp_path / "unsafe.apkg", [{"fields": ["a", "b"]}], extra_members={"../escape": "x"})
    with pytest.raises(ImportError):
        preview_apkg(unsafe)
    empty = tmp_path / "empty.apkg"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("media", "{}")
    with pytest.raises(ImportError):
        preview_apkg(empty)
    bad = tmp_path / "bad.apkg"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ImportError):
        preview_apkg(bad)


def test_apkg_note_limit(tmp_path, monkeypatch):
    path = make_apkg(tmp_path / "deck.apkg", [{"fields": ["a", "b"]}, {"fields": ["c", "d"]}])
    monkeypatch.setattr(exchange, "MAX_ANKI_NOTES", 1)
    with pytest.raises(ImportError):
        preview_apkg(path)


def test_apkg_import_commits_in_one_transaction(tmp_path, store):
    path = make_apkg(tmp_path / "deck.apkg", [{"fields": ["one", "uno"], "tags": "numbers"}])
    preview = preview_apkg(path, existing=[])
    result = commit_import(store, preview, "Spanish (Latin America)", "Imported")
    assert result.added == 1
    card = store.imported_cards("Spanish (Latin America)")[0]
    assert card["card_id"] == card_id_for("Spanish (Latin America)", "one", "uno")
    assert card["tags"] == ["imported"]


# ---- exports and backup ----------------------------------------------------


def test_deck_export_round_trips_through_the_loader(tmp_path, deck_catalog, store):
    data = deck_json(deck_catalog, "Spanish (Latin America)")
    path = tmp_path / "export.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loaded = load_deck_file(path)
    assert loaded.name == "Spanish (Latin America)"
    assert [card.back for card in loaded.topics[0].cards][0] == "Hola"
    assert len(loaded.cards()) == 12


def test_progress_export_has_no_secrets(store, deck_catalog, clock):
    store.set_setting("providers", {"Ollama": {"address": "http://127.0.0.1:11434", "model": "x"}})
    exported = progress_json(store, deck_catalog, "Spanish (Latin America)")
    assert exported["schema_version"] == 1
    assert "providers" in exported["settings"]
    assert all("token" not in key for key in exported["settings"])
    assert exported["reviews"] == []


def test_backup_round_trip_and_damage_detection(tmp_path, store, deck_catalog, clock):
    from core.storage import Storage as StorageClass

    session = StudySession(store, deck_catalog, __import__("core.scheduler", fromlist=["SM2Scheduler"]).SM2Scheduler(), clock=clock)
    card = session.cards("Spanish (Latin America)", "First words")[0]
    session.rate(card, Rating.GOOD)
    store.set_setting("language", "German")

    backup = create_backup(store, deck_catalog, tmp_path / "backups", clock=clock)
    info = inspect_backup(backup)
    assert info.manifest["reviews"] == 1

    target = tmp_path / "restored.db"
    target.write_bytes(b"old database that must be kept")
    exchange.restore_backup(backup, target, clock=clock)
    restored = StorageClass(target)
    try:
        assert restored.review_count() == 1
        assert restored.get_setting("language") == "German"
    finally:
        restored.close()
    assert list(tmp_path.glob("restored.pre-restore-*.db"))

    damaged = tmp_path / "damaged.zip"
    with zipfile.ZipFile(backup) as source, zipfile.ZipFile(damaged, "w") as target_zip:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == exchange.BACKUP_NAME:
                data = data[:-10] + b"0123456789"
            target_zip.writestr(item.filename, data)
    with pytest.raises(BackupError):
        inspect_backup(damaged)


def test_newer_backup_schema_is_refused(tmp_path):
    archive = tmp_path / "future.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("manifest.json", json.dumps({"schema_version": 99, "database_schema": 99, "files": []}))
    with pytest.raises(BackupError):
        inspect_backup(archive)
