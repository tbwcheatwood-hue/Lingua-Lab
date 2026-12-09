"""Study session: the cards, the queue and the review transaction.

The session merges the JSON starter decks with cards the learner imported, so
the window has one place to ask for cards, due counts and reviews.
"""
from __future__ import annotations

import time

from core.decks import Card, DeckCatalog
from core.scheduler import CardState, Rating, Scheduler
from core.storage import Storage

IMPORTED_DECK_ID = "imported"
IMPORTED_TOPIC = "Imported"


class StudySession:
    def __init__(self, store: Storage, catalog: DeckCatalog, scheduler: Scheduler, clock=time.time) -> None:
        self.store = store
        self.catalog = catalog
        self.scheduler = scheduler
        self.clock = clock

    # -- cards -------------------------------------------------------------
    def topics(self, language: str) -> tuple[str, ...]:
        base = list(self.catalog.topics(language))
        for topic in self.store.imported_topics(language):
            if topic not in base:
                base.append(topic)
        return tuple(base)

    def cards(self, language: str, topic: str) -> list[Card]:
        cards = list(self.catalog.cards(language, topic))
        for item in self.store.imported_cards(language, topic):
            cards.append(
                Card(
                    id=item["card_id"],
                    front=item["front"],
                    back=item["back"],
                    accept=tuple(item.get("accept") or ()),
                    tags=tuple(item.get("tags") or ()),
                    deck_id=item.get("deck_id") or IMPORTED_DECK_ID,
                    topic_id=topic,
                    language=language,
                    imported=True,
                    audio=item.get("audio") or "",
                    image=item.get("image") or "",
                )
            )
        return cards

    def card(self, card_id: str, language: str, topic: str) -> Card | None:
        for item in self.cards(language, topic):
            if item.id == card_id:
                return item
        return self.catalog.card(card_id)

    def queue(self, language: str, topic: str) -> list[Card]:
        """Due cards first, then the rest by due date."""
        now = self.clock()
        states = self.store.states(language=language)
        cards = self.cards(language, topic)

        def key(card: Card):
            state = states.get(card.id, {})
            due = int(state.get("due", 0))
            return (due > now, due, card.id)

        return sorted(cards, key=key)

    def due_count(self, cards: list[Card]) -> int:
        now = self.clock()
        states = self.store.states()
        return sum(int(states.get(card.id, {}).get("due", 0)) <= now for card in cards)

    def state(self, card: Card) -> CardState:
        return CardState.from_dict(self.store.card_state(card.id))

    # -- reviews -----------------------------------------------------------
    def rate(self, card: Card, rating: Rating | int):
        """Schedule one card and commit the event and state together."""
        now = self.clock()
        wanted = Rating(int(rating))

        def schedule(before: dict) -> dict:
            return self.scheduler.rate(CardState.from_dict(before), wanted, now).to_dict()

        after, _event_id = self.store.record_scheduled_review(
            card_id=card.id,
            deck_id=card.deck_id or IMPORTED_DECK_ID,
            language=card.language,
            rating=int(rating),
            reviewed_at=now,
            scheduler=self.scheduler.name,
            schedule=schedule,
        )
        return CardState.from_dict(after)

    # -- quizzes -----------------------------------------------------------
    def record_quiz(self, language: str, topic: str, score: int, total: int) -> int:
        return self.store.record_quiz(language, topic, score, total)

    def best_quiz(self, language: str, topic: str) -> int | None:
        return self.store.quiz_best(language, topic)

    # -- summary -----------------------------------------------------------
    def reviewed_total(self, language: str) -> int:
        return len(self.store.states(language=language))

    def ai_replies(self, language: str) -> int:
        return self.store.counter(f"ai_replies:{language}", 0)

    def bump_ai_replies(self, language: str) -> int:
        count = self.ai_replies(language) + 1
        self.store.set_counter(f"ai_replies:{language}", count)
        return count
