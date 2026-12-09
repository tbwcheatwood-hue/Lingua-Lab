"""Window workflows for the reader, conjugation, stories, media and server controls."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tkinter as tk

import pytest

from core.dictionary import DictionaryIndex
from core.frequency import FrequencyList

DISPLAY = bool(os.environ.get("DISPLAY") or os.environ.get("LINGUA_GUI_TEST"))
pytestmark = pytest.mark.skipif(not DISPLAY, reason="no graphical session")


@pytest.fixture
def app(tmp_path, gui_root):
    from ui.app import LinguaLab

    root = tk.Toplevel(gui_root)
    application = LinguaLab(root, tmp_path / "progress.json")
    root.update()
    yield root, application
    if application._alive:
        try:
            application.close()
        except tk.TclError:
            pass


def pump(root, seconds=0.15):
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


def test_lookup_uses_a_loaded_offline_pack(app, tmp_path):
    root, application = app
    packs = tmp_path / "packs"
    packs.mkdir()
    (packs / "es.json").write_text(
        json.dumps({"language": "es", "words": [{"term": "café", "definitions": ["coffee"], "grammar": "noun"}]}),
        encoding="utf-8",
    )
    application.dictionary = DictionaryIndex(packs)
    application.frequency = type(application.frequency)(lists=[FrequencyList("es", ["hola", "café"])])
    application.frequency.lists["es-419"] = application.frequency.lists["es"]
    application.lookup("café")
    pump(root)
    dialog = application._lookup
    assert dialog is not None
    text = dialog.result.get("1.0", "end")
    assert "coffee" in text and "Offline dictionary" in dialog.flag.cget("text")
    assert "Top 1k" in dialog.frequency.cget("text")
    dialog.set_status("known")
    assert application.store.word_status("Spanish (Latin America)", "café") == "known"
    dialog.add_button.invoke()
    pump(root)
    assert application.store.count_imported() == 1
    dialog.destroy()


def test_reader_colours_words_and_meters_comprehension(app):
    root, application = app
    text_id = application.store.add_text("A story", "Hola, quiero un café.", "text")
    application.reader_view.refresh_list()
    row = next(item for item in application.store.texts() if item["id"] == text_id)
    application.reader_view.load(row)
    pump(root)
    assert application.reader_view.document is not None
    assert "Known 0%" in application.reader_view.meter.cget("text")
    assert application.reader_view.text.tag_ranges("unknown")
    application.store.set_word_status("Spanish (Latin America)", "hola", "known")
    application.reader_view.refresh_text()
    assert "Known 25%" in application.reader_view.meter.cget("text")
    application.reader_view.text.insert("end", "")  # moving in the text saves the line


def test_conjugation_drill_answers_and_scores(app):
    root, application = app
    view = application.conjugation_view
    view.tense.set("Presente")
    view.pronoun.set("yo")
    view.start()
    assert view.question is not None
    expected = view.question["answer"]
    view.entry_var.set(expected)
    view.check()
    assert "Correct" in view.feedback.cget("text")
    assert "Score: 1 / 1" in view.score.cget("text")
    assert "disabled" in view.check_button.state()
    view.start()
    assert view.question is not None


def test_story_falls_back_offline_without_a_model(app):
    root, application = app
    view = application.story_view
    application.model.set("")
    view.generate()
    pump(root, 0.05)
    assert view.current is not None
    assert view.current.source == "offline"
    assert "not a generated story" in view.note.cget("text")
    assert view.text.get("1.0", "end").strip()
    assert len(view.text.tag_names()) > 1


def test_media_subtitles_load_and_playback_explains_missing_media(app, tmp_path):
    root, application = app
    subtitle = tmp_path / "clip.srt"
    subtitle.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nHola\n\n2\n00:00:04,000 --> 00:00:05,000\nAdiós\n",
        encoding="utf-8",
    )
    application.media_view._load_subtitle_file(subtitle)
    assert application.media_view.listbox.size() == 2
    application.media_view.listbox.selection_set(0)
    application.media_view.preview_cue()
    assert "Hola" in application.media_view.native.cget("text")
    application.media_view.play_line()
    assert "Open a media file" in application.media_view.info.cget("text")


def test_close_stops_a_media_child(app):
    root, application = app
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        application.media_view.process = child
        application.close()
        assert child.poll() is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_job_handler_tclerror_keeps_polling(app):
    root, application = app

    def fail(value, error):
        raise tk.TclError("dialog was closed")

    application.run_job(lambda: "ok", fail)
    deadline = time.time() + 2
    while application.jobs.results.empty() and time.time() < deadline:
        time.sleep(0.01)
    before = application._after_id
    try:
        application.process_jobs()
    except tk.TclError:
        pass
    assert application._after_id != before


def test_add_card_uses_the_explicit_language(app):
    root, application = app
    application.add_card("Hello", "こんにちは", language="Japanese")
    rows = application.store.imported_cards("Japanese")
    assert any(row["back"] == "こんにちは" for row in rows)


def test_companion_controls_refuse_a_short_pin(app):
    root, application = app
    view = application.connect
    view.make_pin()
    assert 6 <= len(view.companion_pin.get()) <= 8
    view.companion_pin.set("12345")
    view.start_companion()
    assert "at least 6" in view.companion_note.cget("text")
    view.companion_pin.set("123456")
    view.companion_port.set("not-a-port")
    view.start_companion()
    assert "port must be a number" in view.companion_note.cget("text")
