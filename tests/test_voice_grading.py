"""Pure checks for tutor text cleanup and hands-free grading."""
from __future__ import annotations

from types import SimpleNamespace

from engine.providers import _clean, _parse_json
from ui.voice import grade_spoken, prompt_finished


def test_clean_keeps_normal_i_think_text():
    assert _clean("I think this helps.") == "I think this helps."
    assert _clean("I think you should use quiero.") == "I think you should use quiero."


def test_clean_removes_completed_and_unclosed_thinking_blocks():
    open_tag = "\x3cthink\x3e"
    close_tag = "\x3c/think\x3e"
    assert _clean(f"{open_tag}private{close_tag}Hola") == "Hola"
    assert _clean(f"Hola {open_tag}unfinished") == "Hola"
    assert _clean("\nthink private\nresponse\nHola") == "Hola"


def test_structured_reply_with_i_think_still_parses():
    text = '{"reply": "I think this helps", "coaching_note": "ok"}'
    cleaned = _clean(text)
    assert _parse_json(cleaned) == {"reply": "I think this helps", "coaching_note": "ok"}


def test_grading_accepts_a_stored_alternative():
    card = SimpleNamespace(back="Obrigado / Obrigada", accept=("Obrigado", "Obrigada"))
    assert grade_spoken(card, "Obrigada", {"ratio": 0.333}, None) is True


def test_grading_accepts_a_phoneme_match_even_when_spelling_differs():
    card = SimpleNamespace(back="vaca", accept=())
    score = SimpleNamespace(ok=True)
    assert grade_spoken(card, "baca", {"ratio": 0.0}, score) is True


def test_grading_rejects_a_wrong_answer():
    card = SimpleNamespace(back="hola", accept=())
    score = SimpleNamespace(ok=False)
    assert grade_spoken(card, "adios", {"ratio": 0.2}, score) is False
    assert grade_spoken(card, "   ", {"ratio": 0.0}, None) is False


def test_prompt_finished_waits_for_synthesis_and_playback():
    class Speech:
        def __init__(self, speaking):
            self._speaking = speaking

        def speaking(self):
            return self._speaking

    class Jobs:
        def __init__(self, busy):
            self.busy = busy

    assert prompt_finished(Jobs(True), Speech(False)) is False
    assert prompt_finished(Jobs(False), Speech(True)) is False
    assert prompt_finished(Jobs(False), Speech(False)) is True
