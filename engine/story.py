"""The i+1 story: about 90% known words and a few weak or target words."""
from __future__ import annotations

from dataclasses import dataclass, field

from engine.net import TutorError
from engine.providers import chat_structured

STORY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "lines", "target_words"],
    "properties": {
        "title": {"type": "string"},
        "lines": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        "target_words": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
    },
}


@dataclass
class Story:
    title: str
    lines: list[str]
    target_words: list[str] = field(default_factory=list)
    source: str = "model"
    note: str = ""


def choose_targets(known_words, weak_cards, limit: int = 6) -> list[str]:
    words: list[str] = []
    for card in weak_cards:
        value = (card.back if hasattr(card, "back") else str(card)).strip()
        if value and value not in words:
            words.append(value)
        if len(words) >= limit:
            return words
    for word in known_words:
        if word not in words:
            words.append(word)
        if len(words) >= limit:
            break
    return words


def build_prompt(language: str, level: str, known: list[str], weak_cards, targets: list[str]) -> tuple[str, list]:
    known_text = ", ".join(known[:80]) or "(the learner has not marked words as known yet)"
    weak_text = "; ".join(f"{getattr(card, 'front', '')} → {getattr(card, 'back', '')}" for card in weak_cards[:10]) or "(none)"
    system = (
        f"You write a very short {language} story or dialogue for a {level} learner. "
        "Use about 90% words the learner already knows and weave in the target words. "
        "Keep every line short. Use only the target language in the story lines. "
        "Return JSON with title, lines and target_words. Do not add a translation."
    )
    user = (
        f"Known words: {known_text}\n"
        f"Weak cards: {weak_text}\n"
        f"Target words to include: {', '.join(targets) or '(choose a few from the weak cards)'}\n"
        "Write 5 to 10 short lines."
    )
    return system, [("user", user)]


def generate(engine, base, token, model, language, level, known, weak_cards, targets=None) -> Story:
    """Ask the local model, with a plain-text fallback that is still usable."""
    targets = targets or choose_targets(known, weak_cards)
    system, history = build_prompt(language, level, list(known), weak_cards, targets)
    data, text = chat_structured(engine, base, token, model, system, history, STORY_SCHEMA)
    if data is not None:
        lines = [line.strip() for line in data["lines"] if line.strip()]
        if lines:
            return Story(
                title=data["title"].strip() or "A short story",
                lines=lines,
                target_words=list(data.get("target_words") or targets),
                source="model",
                note="Model-generated for your known and weak words. Check unusual phrasing with a dictionary.",
            )
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        raise TutorError("The model returned no story.")
    return Story(
        title="A short story",
        lines=lines,
        target_words=targets,
        source="model-plain",
        note="The model did not follow the story format, so its plain reply is shown.",
    )


def offline_story(language: str, weak_cards, known: list[str], targets=None) -> Story:
    """A usable passage from the learner's own cards when no model is set up."""
    targets = targets or choose_targets(known, weak_cards)
    lines = []
    for card in weak_cards[:6]:
        front = getattr(card, "front", "")
        back = getattr(card, "back", "")
        if back:
            lines.append(back if not front else f"{back}")
    if not lines:
        lines = [f"Add a few cards in {language}, then come back for a story."]
    return Story(
        title="Your card passage (offline)",
        lines=lines,
        target_words=targets,
        source="offline",
        note=(
            "No local model is configured, so this is a sentence passage built from your weakest cards, "
            "not a generated story. Set up a model in Connection to generate an i+1 story."
        ),
    )


def target_ratio(lines: list[str], known: list[str], targets: list[str]) -> float:
    """Share of target words in the story, for the i+1 hint."""
    words = " ".join(lines).casefold().split()
    if not words:
        return 0.0
    wanted = {word.casefold() for phrase in targets if phrase.strip() for word in phrase.split()}
    hits = sum(1 for word in words if word.strip(".,;:!?¡¿\"'") in wanted)
    return hits / len(words)


def as_text(story: Story) -> str:
    return story.title + "\n\n" + "\n".join(story.lines) + (f"\n\n{story.note}" if story.note else "")


__all__ = [
    "STORY_SCHEMA",
    "Story",
    "build_prompt",
    "choose_targets",
    "generate",
    "offline_story",
    "target_ratio",
    "as_text",
]
