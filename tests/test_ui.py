"""Window workflows. Runs only where a display is available."""
from __future__ import annotations

import os
import time
import tkinter as tk

import pytest

DISPLAY = bool(os.environ.get("DISPLAY") or os.environ.get("LINGUA_GUI_TEST"))
pytestmark = pytest.mark.skipif(not DISPLAY, reason="no graphical session")


@pytest.fixture
def app(tmp_path, gui_root):
    from ui.app import LinguaLab

    root = tk.Toplevel(gui_root)
    application = LinguaLab(root, tmp_path / "progress.json")
    root.update()
    yield root, application
    application.close()


def pump(root, seconds=0.05):
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


def test_first_run_opens_the_spanish_lesson(app):
    root, application = app
    assert application.active_language == "Spanish (Latin America)"
    assert application.tabs.index(application.tabs.select()) == application.tabs.index(application.practice_panel)
    assert application.practice.banner.winfo_ismapped()
    assert application.front.cget("text") == "Hello"
    assert "Spanish" in application.practice.banner.winfo_children()[0].cget("text")


def test_shortcuts_reveal_and_rate_and_do_not_fire_while_typing(app):
    root, application = app
    root.focus_force()
    root.update()
    root.event_generate("<KeyPress>", keysym="space")
    root.update()
    assert application.back.cget("text") == "Hola"
    root.event_generate("<KeyPress>", keysym="3")
    root.update()
    assert application.store.review_count() == 1
    assert application.store.card_state("es-latam-first-words-01")["reps"] == 1

    # Typing a digit in the composer must not rate a card.
    application.tabs.select(application.tutor_panel)
    application.draft.focus_set()
    root.update()
    before = application.store.review_count()
    application.draft.insert("1.0", "3")
    root.event_generate("<KeyPress>", keysym="3")
    root.update()
    assert application.store.review_count() == before
    assert "3" in application.draft.get("1.0", "end-1c")


def test_cloze_accepts_an_answer_and_advances(app):
    from core.textnorm import cloze_prompt

    root, application = app
    application.drill.set("Cloze")
    application.practice.reset()
    root.update()
    card = application.practice.current_card()
    prompt, answer = cloze_prompt(card)
    assert application.front.cget("text") == prompt
    application.practice.entry_var.set(answer)
    application.practice.check_drill()
    root.update()
    assert "Correct" in application.back.cget("text")
    assert application.store.review_count() == 1
    application.practice.next_drill()
    root.update()
    assert application.practice.card_index == 1


def test_dictation_shows_the_standard_spelling_for_a_wrong_answer(app):
    root, application = app
    application.drill.set("Dictation")
    application.practice.reset()
    root.update()
    card = application.practice.current_card()
    assert application.front.cget("text") == "Listen, then type or say the phrase"
    application.practice.entry_var.set("completely wrong")
    application.practice.check_drill()
    root.update()
    text = application.back.cget("text")
    assert "Not quite" in text and card.back in text


def test_progress_dashboard_explains_empty_then_fills(app):
    root, application = app
    application.tabs.select(application.progress_panel)
    application.progress_view.refresh()
    root.update()
    assert "No cards to rank yet" in application.progress_view.empty.cget("text")
    assert "due today" in application.progress_view.summary.cget("text")

    application.tabs.select(application.practice_panel)
    root.focus_force()
    root.event_generate("<KeyPress>", keysym="space")
    root.event_generate("<KeyPress>", keysym="1")
    root.update()
    application.progress_view.refresh()
    root.update()
    assert "1 review" in application.progress_view.summary.cget("text")
    assert "Hello" in application.progress_view.weak_list.get("1.0", "end")


def test_lookup_without_a_model_keeps_the_lesson_usable(app):
    root, application = app
    application.lookup("café")
    root.update()
    pump(root, 0.1)
    dialog = application._lookup
    assert dialog is not None
    assert "No model is configured" in dialog.result.get("1.0", "end")
    assert "disabled" in dialog.add_button.state()
    dialog.destroy()
    assert application.practice.current_card() is not None


def test_import_dialog_previews_and_imports(app, tmp_path):
    root, application = app
    csv_path = tmp_path / "cards.csv"
    csv_path.write_text("Front,Back\nHello,Hola\nBread,Pan\n,broken\n", encoding="utf-8")
    application.open_import(str(csv_path))
    deadline = time.time() + 15
    while time.time() < deadline and getattr(application, "_import_dialog", None) is None:
        root.update()
        time.sleep(0.01)
    dialog = application._import_dialog
    assert dialog is not None
    assert "1 ready" in dialog.summary.cget("text")
    dialog.commit_button.invoke()
    root.update()
    assert application.store.count_imported() == 1
    assert "Imported" in application.session.topics("Spanish (Latin America)")
