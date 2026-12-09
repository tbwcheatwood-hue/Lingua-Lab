"""i+1 story prompts, model parsing and the offline fallback."""
from __future__ import annotations

import types

import pytest

from core.decks import Card
from engine import story
from engine.providers import TutorError

CARDS = [
    Card(id="a", front="Water, please", back="Agua, por favor", language="Spanish (Latin America)"),
    Card(id="b", front="The bill", back="La cuenta", language="Spanish (Latin America)"),
]


def test_choose_targets_uses_weak_cards_first():
    assert story.choose_targets(["hola", "café"], CARDS, limit=2) == ["Agua, por favor", "La cuenta"]
    assert story.choose_targets(["hola"], [], limit=1) == ["hola"]


def test_prompt_names_known_weak_and_targets():
    system, history = story.build_prompt("Spanish (Latin America)", "A1", ["hola", "café"], CARDS, ["La cuenta"])
    assert "90%" in system and "Spanish" in system
    assert "hola, café" in history[0][1]
    assert "La cuenta" in history[0][1]
    assert "Water, please" in history[0][1]


def test_generate_validates_the_structured_story(monkeypatch):
    def fake(*args, **kwargs):
        return {"title": "En el café", "lines": ["Hola.", "Quiero un café.", "La cuenta, por favor."], "target_words": ["La cuenta"]}, "{}"

    monkeypatch.setattr(story, "chat_structured", fake)
    result = story.generate("LM Studio", "http://127.0.0.1:1", "", "m", "Spanish", "A1", ["hola"], CARDS)
    assert result.source == "model"
    assert len(result.lines) == 3
    assert "Model-generated" in result.note


def test_generate_falls_back_to_plain_text(monkeypatch):
    monkeypatch.setattr(story, "chat_structured", lambda *a, **k: (None, "Hola.\nQuiero un café."))
    result = story.generate("LM Studio", "http://127.0.0.1:1", "", "m", "Spanish", "A1", [], CARDS)
    assert result.source == "model-plain"
    assert result.lines == ["Hola.", "Quiero un café."]
    assert "plain reply" in result.note


def test_generate_with_no_reply_raises(monkeypatch):
    monkeypatch.setattr(story, "chat_structured", lambda *a, **k: (None, "   "))
    with pytest.raises(TutorError):
        story.generate("LM Studio", "http://127.0.0.1:1", "", "m", "Spanish", "A1", [], CARDS)


def test_offline_story_is_built_from_cards():
    result = story.offline_story("Spanish (Latin America)", CARDS, ["hola"])
    assert result.source == "offline"
    assert result.lines == ["Agua, por favor", "La cuenta"]
    assert "not a generated story" in result.note


def test_target_ratio_and_text():
    assert story.target_ratio(["La cuenta, por favor."], [], ["La cuenta"]) == 0.5
    assert story.target_ratio([], [], []) == 0.0
    text = story.as_text(story.Story("Title", ["One.", "Two."], ["One"], note="Note."))
    assert text.startswith("Title\n\nOne.\nTwo.")
    assert text.endswith("Note.")
