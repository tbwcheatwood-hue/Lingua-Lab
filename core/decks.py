"""Versioned JSON starter decks: loading, validation and lookup.

The JSON files in ``decks/`` are the source of truth. Each deck has a stable
``deck_id``, explicit source and target language tags, and every card has a
stable ``id``. ``lessons.py`` remains a compatibility shim over this module.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SCHEMA_VERSION = 1
DECK_ID = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})?$")
CARD_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
LOCALE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
MAX_TEXT = 500

# Deck order shown in the window. Spanish stays the default, as in v0.1.
DECK_ORDER = (
    "es-latam",
    "fr",
    "de",
    "it",
    "pt-br",
    "ja",
    "ko",
    "zh-cn",
    "nl",
    "sv",
    "tr",
    "pl",
)
DEFAULT_LANGUAGE = "Spanish (Latin America)"


class DeckError(ValueError):
    """A deck file does not follow the deck schema."""


@dataclass(frozen=True)
class Card:
    id: str
    front: str
    back: str
    accept: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    cloze: str | None = None
    deck_id: str = ""
    topic_id: str = ""
    language: str = ""
    note: str = ""
    imported: bool = False
    audio: str = ""
    image: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "front": self.front,
            "back": self.back,
            "accept": list(self.accept),
            "tags": list(self.tags),
            "cloze": self.cloze,
            "deck_id": self.deck_id,
            "topic_id": self.topic_id,
            "language": self.language,
            "audio": self.audio,
            "image": self.image,
        }


@dataclass(frozen=True)
class Topic:
    id: str
    name: str
    cards: tuple[Card, ...]


@dataclass(frozen=True)
class Deck:
    id: str
    name: str
    source_language: str
    target_language: str
    target_locale: str
    notes: str
    topics: tuple[Topic, ...]

    def cards(self) -> list[Card]:
        return [card for topic in self.topics for card in topic.cards]


@dataclass
class DeckCatalog:
    decks: tuple[Deck, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        self.by_name = {deck.name: deck for deck in self.decks}
        self.by_id = {deck.id: deck for deck in self.decks}
        self.by_card = {card.id: card for deck in self.decks for card in deck.cards()}

    def __bool__(self) -> bool:
        return bool(self.decks)

    def languages(self) -> tuple[str, ...]:
        return tuple(deck.name for deck in self.decks)

    def topics(self, language: str | None = None) -> tuple[str, ...]:
        if language and language in self.by_name:
            return tuple(topic.name for topic in self.by_name[language].topics)
        seen: dict[str, None] = {}
        for deck in self.decks:
            for topic in deck.topics:
                seen.setdefault(topic.name, None)
        return tuple(seen)

    def deck(self, language: str) -> Deck | None:
        return self.by_name.get(language)

    def cards(self, language: str, topic: str) -> list[Card]:
        deck = self.by_name.get(language)
        if deck is None:
            return []
        for item in deck.topics:
            if item.name == topic:
                return list(item.cards)
        return []

    def note(self, language: str) -> str:
        deck = self.by_name.get(language)
        return deck.notes if deck and deck.notes else "Practice at your own pace. Cards you miss return sooner."

    def card(self, card_id: str) -> Card | None:
        return self.by_card.get(card_id)

    def topic_of(self, card_id: str) -> str | None:
        card = self.by_card.get(card_id)
        if card is None:
            return None
        for deck in self.decks:
            for topic in deck.topics:
                if any(c.id == card_id for c in topic.cards):
                    return topic.name
        return None


def decks_dir() -> Path:
    """Find the deck directory in a source checkout, a wheel or the .deb."""
    override = os.environ.get("LINGUA_LAB_DECKS")
    if override:
        return Path(override).expanduser()
    here = Path(__file__).resolve()
    candidates = [
        here.parents[1] / "decks",  # source checkout and /usr/share/lingua-lab
        Path(sys.prefix) / "share" / "lingua-lab" / "decks",  # pip data-files
        Path("/usr/share/lingua-lab/decks"),  # system package
        here.parent / "decks",  # deck directory inside the package
    ]
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("*.json")):
            return candidate
    return candidates[0]


def load_deck_file(path: Path | str) -> Deck:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DeckError(f"{path.name}: cannot read deck ({exc})") from exc
    except ValueError as exc:
        raise DeckError(f"{path.name}: not valid JSON ({exc})") from exc
    if not isinstance(raw, dict):
        raise DeckError(f"{path.name}: the deck must be a JSON object")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise DeckError(f"{path.name}: unsupported schema_version {raw.get('schema_version')!r}")
    deck_id = _text(raw, "deck_id", 32, path)
    if not DECK_ID.match(deck_id):
        raise DeckError(f"{path.name}: deck_id must look like 'es' or 'pt-br'")
    name = _text(raw, "name", 80, path)
    source = _text(raw, "source_language", 8, path)
    target = _text(raw, "target_language", 8, path)
    if not LOCALE.match(source) or not LOCALE.match(target):
        raise DeckError(f"{path.name}: source_language and target_language must be language tags")
    if source == target:
        raise DeckError(f"{path.name}: source_language and target_language must differ")
    locale = raw.get("target_locale") or target
    if not isinstance(locale, str) or not LOCALE.match(locale):
        raise DeckError(f"{path.name}: target_locale must be a locale tag")
    notes = raw.get("notes") or ""
    if not isinstance(notes, str) or len(notes) > 600:
        raise DeckError(f"{path.name}: notes must be a short string")
    raw_topics = raw.get("topics")
    if not isinstance(raw_topics, list) or not raw_topics:
        raise DeckError(f"{path.name}: topics must be a non-empty list")

    topics: list[Topic] = []
    seen_topic_names: set[str] = set()
    seen_cards: set[str] = set()
    for entry in raw_topics:
        if not isinstance(entry, dict):
            raise DeckError(f"{path.name}: each topic must be an object")
        topic_name = _text(entry, "name", 80, path)
        topic_id = _text(entry, "id", 40, path)
        if topic_name in seen_topic_names:
            raise DeckError(f"{path.name}: duplicate topic name {topic_name!r}")
        seen_topic_names.add(topic_name)
        raw_cards = entry.get("cards")
        if not isinstance(raw_cards, list) or not raw_cards:
            raise DeckError(f"{path.name}: topic {topic_name!r} needs at least one card")
        cards: list[Card] = []
        for item in raw_cards:
            if not isinstance(item, dict):
                raise DeckError(f"{path.name}: each card must be an object")
            card_id = _text(item, "id", 64, path)
            if not CARD_ID.match(card_id):
                raise DeckError(f"{path.name}: card id {card_id!r} is not a stable slug")
            if card_id in seen_cards:
                raise DeckError(f"{path.name}: duplicate card id {card_id!r}")
            seen_cards.add(card_id)
            front = _text(item, "front", MAX_TEXT, path)
            back = _text(item, "back", MAX_TEXT, path)
            accept = item.get("accept") or []
            if not isinstance(accept, list) or not all(isinstance(v, str) and 0 < len(v) <= MAX_TEXT for v in accept):
                raise DeckError(f"{path.name}: accept must be a list of strings")
            tags = item.get("tags") or []
            if not isinstance(tags, list) or not all(isinstance(v, str) and 0 < len(v) <= 40 for v in tags):
                raise DeckError(f"{path.name}: tags must be a list of short strings")
            cloze = item.get("cloze")
            if cloze is not None and (not isinstance(cloze, str) or "___" not in cloze):
                raise DeckError(f"{path.name}: cloze must contain '___' or be absent")
            cards.append(
                Card(
                    id=card_id,
                    front=front,
                    back=back,
                    accept=tuple(accept),
                    tags=tuple(tags),
                    cloze=cloze,
                    deck_id=deck_id,
                    topic_id=topic_id,
                    language=name,
                )
            )
        topics.append(Topic(id=topic_id, name=topic_name, cards=tuple(cards)))
    return Deck(
        id=deck_id,
        name=name,
        source_language=source,
        target_language=target,
        target_locale=locale,
        notes=notes,
        topics=tuple(topics),
    )


def load_decks(directory: Path | str | None = None) -> DeckCatalog:
    """Load and validate every ``*.json`` deck in a directory."""
    directory = Path(directory) if directory else decks_dir()
    if not directory.is_dir():
        return DeckCatalog(())
    decks: list[Deck] = []
    seen_ids: set[str] = set()
    seen_cards: set[str] = set()
    order = {deck_id: index for index, deck_id in enumerate(DECK_ORDER)}
    paths = sorted(directory.glob("*.json"), key=lambda p: (order.get(p.stem, len(order)), p.stem))
    for path in paths:
        deck = load_deck_file(path)
        if deck.id in seen_ids:
            raise DeckError(f"{path.name}: duplicate deck_id {deck.id!r}")
        seen_ids.add(deck.id)
        for card in deck.cards():
            if card.id in seen_cards:
                raise DeckError(f"{path.name}: card id {card.id!r} appears in more than one deck")
            seen_cards.add(card.id)
        decks.append(deck)
    return DeckCatalog(tuple(decks))


_CATALOG: DeckCatalog | None = None


def catalog() -> DeckCatalog:
    """The process-wide catalog, loaded once."""
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = load_decks()
    return _CATALOG


def reload_catalog(directory: Path | str | None = None) -> DeckCatalog:
    global _CATALOG
    _CATALOG = load_decks(directory)
    return _CATALOG


def _text(raw: dict, key: str, limit: int, path: Path) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise DeckError(f"{path.name}: {key} must be a non-empty string of at most {limit} characters")
    return value.strip()


# ---- v0.1 compatibility ----------------------------------------------------

CAT = catalog()
LANGUAGES = {
    deck.name: tuple(tuple(card.back for card in topic.cards) for topic in deck.topics) for deck in CAT.decks
}
TOPICS = {topic.name: tuple(card.front for card in topic.cards) for topic in (CAT.decks[0].topics if CAT.decks else ())}
NOTES = {deck.name: deck.notes for deck in CAT.decks if deck.notes}


def deck(language: str, topic: str) -> list[tuple[str, str]]:
    """Legacy ``(front, back)`` pairs."""
    return [(card.front, card.back) for card in CAT.cards(language, topic)]


def language_names() -> tuple[str, ...]:
    return CAT.languages()


def topic_names() -> tuple[str, ...]:
    return CAT.topics()


def note(language: str) -> str:
    return CAT.note(language)


__all__ = [
    "CARD_ID",
    "DECK_ORDER",
    "DEFAULT_LANGUAGE",
    "Card",
    "Deck",
    "DeckCatalog",
    "DeckError",
    "LANGUAGES",
    "NOTES",
    "SCHEMA_VERSION",
    "TOPICS",
    "Topic",
    "catalog",
    "deck",
    "decks_dir",
    "language_names",
    "load_deck_file",
    "load_decks",
    "note",
    "reload_catalog",
    "topic_names",
]
