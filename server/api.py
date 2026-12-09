"""The companion API core, independent of the web framework.

The same store and scheduler as the desktop window are used, so a review from a
phone lands in the same database. Every call needs the PIN/token; the server
refuses to start without one.
"""
from __future__ import annotations

import hmac
from pathlib import Path

from core.decks import Card, DeckCatalog
from core.paths import media_dir
from core.scheduler import CardState, Rating
from core.storage import Storage
from core.study import StudySession

MIN_TOKEN = 6
MAX_TOKEN = 128


class CompanionError(ValueError):
    """A companion request is not valid."""


class CompanionAPI:
    def __init__(self, store: Storage, catalog: DeckCatalog, scheduler, token: str, clock=None, language: str | None = None) -> None:
        token = (token or "").strip()
        if not MIN_TOKEN <= len(token) <= MAX_TOKEN:
            raise CompanionError(f"The access PIN must be {MIN_TOKEN} to {MAX_TOKEN} characters.")
        self.store = store
        self.catalog = catalog
        self.scheduler = scheduler
        self.token = token
        self.clock = clock or store.clock
        self.language = language
        self.session = StudySession(store, catalog, scheduler, self.clock)

    # -- auth --------------------------------------------------------------
    def check_token(self, value: str | None) -> bool:
        if not value:
            return False
        value = value.strip()
        if value.lower().startswith("bearer "):
            value = value[7:].strip()
        return hmac.compare_digest(value, self.token)

    # -- cards -------------------------------------------------------------
    def card_map(self) -> dict[str, Card]:
        cards = {card.id: card for deck in self.catalog.decks for card in deck.cards()}
        for language in self.catalog.languages():
            for topic in self.session.topics(language):
                for card in self.session.cards(language, topic):
                    cards.setdefault(card.id, card)
        return cards

    def due(self, limit: int = 60) -> list[dict]:
        now = int(self.clock())
        states = self.store.states(language=self.language)
        cards = self.card_map()
        rows = []
        for card in cards.values():
            if self.language and card.language != self.language:
                continue
            state = states.get(card.id, {})
            due = int(state.get("due", 0))
            if due > now:
                continue
            rows.append(
                {
                    "id": card.id,
                    "front": card.front,
                    "back": card.back,
                    "language": card.language,
                    "deck": card.deck_id,
                    "topic": card.topic_id,
                    "due": due,
                    "reps": int(state.get("reps", 0)),
                    "lapses": int(state.get("lapses", 0)),
                    "audio": bool(card.audio),
                    "image": bool(card.image),
                }
            )
        rows.sort(key=lambda item: (item["due"], item["id"]))
        return rows[: max(1, min(int(limit), 200))]

    def review(self, card_id: str, rating) -> dict:
        try:
            rating = int(rating)
        except (TypeError, ValueError):
            raise CompanionError("rating must be 1, 2, 3 or 4") from None
        if rating not in (1, 2, 3, 4):
            raise CompanionError("rating must be 1, 2, 3 or 4")
        card = self.card_map().get(card_id)
        if card is None:
            raise CompanionError("unknown card")
        now = int(self.clock())
        wanted = Rating(rating)

        def schedule(before: dict) -> dict:
            return self.scheduler.rate(CardState.from_dict(before), wanted, now).to_dict()

        after, _event_id = self.store.record_scheduled_review(
            card_id=card.id,
            deck_id=card.deck_id or "imported",
            language=card.language,
            rating=rating,
            reviewed_at=now,
            scheduler=self.scheduler.name,
            schedule=schedule,
            source="companion",
        )
        return {"card_id": card.id, "rating": rating, "due": after["due"], "interval": after["interval"]}

    def stats(self) -> dict:
        cards = self.card_map()
        states = self.store.states(language=self.language)
        if self.language:
            cards = {card_id: card for card_id, card in cards.items() if card.language == self.language}
        now = int(self.clock())
        due = sum(int(states.get(card_id, {}).get("due", 0)) <= now for card_id in cards)
        return {
            "due": due,
            "cards": len(cards),
            "known_words": self.store.known_count(self.language),
            "streak": self.store.streak(),
            "reviews": self.store.review_count(self.language),
            "language": self.language or (self.catalog.languages() or ("",))[0],
        }

    def audio_for(self, card_id: str) -> Path | None:
        card = self.card_map().get(card_id)
        if card is None or not card.audio:
            return None
        path = Path(card.audio).expanduser()
        try:
            resolved = path.resolve()
            base = media_dir().resolve()
            resolved.relative_to(base)
        except (OSError, ValueError):
            return None
        return resolved if resolved.is_file() else None


__all__ = ["CompanionAPI", "CompanionError", "MAX_TOKEN", "MIN_TOKEN"]
