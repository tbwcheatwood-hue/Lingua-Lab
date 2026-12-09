"""The i+1 story view: generate, read, look up, listen."""
from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk

from core.decks import Card
from engine import story as stories


class StoryView:
    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.current = None
        self._build()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "i+1 story", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "A short story mixes about 90% words you marked known with a few weak cards. "
            "Without a local model, the offline passage uses your own cards instead.",
            10,
            palette.muted,
            wraplength=700,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))

        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 8))
        self.make_button = kit.button(row, "Generate story", self.generate, True)
        self.make_button.pack(side="left")
        kit.button(row, "Play", self.play).pack(side="left", padx=6)
        kit.button(row, "Stop", lambda: self.app.cancel_speech()).pack(side="left")
        kit.button(row, "Look up selection (L)", lambda: self.app.lookup()).pack(side="left", padx=6)
        self.note = kit.label(p, "", 9, palette.muted, anchor="w", wraplength=700, justify="left")
        self.note.pack(fill="x", pady=(0, 6))
        self.text = kit.reading_pane(p, height=14, size=13)
        self.text.pack(fill="both", expand=True)
        self.text.bind("<Double-Button-1>", lambda _: self.app.lookup())
        self.targets = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=700, justify="left")
        self.targets.pack(fill="x", pady=(8, 0))

    def known_words(self) -> list[str]:
        statuses = self.app.store.word_statuses(self.app.active_language)
        return [word for word, status in statuses.items() if status == "known"]

    def weak_cards(self) -> list[Card]:
        language = self.app.active_language
        cards = {}
        for topic in self.app.session.topics(language):
            for card in self.app.session.cards(language, topic):
                cards[card.id] = card
        result = []
        for row in self.app.store.weakest_cards(language=language, limit=10):
            card = cards.get(row["card_id"])
            if card is not None:
                result.append(card)
        if not result:
            topic = self.app.topic.get()
            result = self.app.session.cards(language, topic)[:5]
        return result

    def generate(self) -> None:
        if self.app.busy:
            return
        language, level = self.app.active_language, self.app.level.get()
        known = self.known_words()
        weak = self.weak_cards()
        targets = stories.choose_targets(known, weak)
        model = self.app.model.get().strip()
        if not model:
            self.show(stories.offline_story(language, weak, known, targets))
            return
        engine, base, token, _model = (*self.app.current_server(), model)
        self.note.configure(text="Writing a story from your known and weak words…")
        self.make_button.state(["disabled"])

        def done(result, error):
            self.make_button.state(["!disabled"])
            if error:
                self.note.configure(text=error)
                return
            self.show(result)

        self.app.run_job(
            lambda: stories.generate(engine, base, token, model, language, level, known, weak, targets),
            done,
            label="story",
        )

    def show(self, result) -> None:
        self.current = result
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("end", result.title + "\n\n")
        for line in result.lines:
            for token in re.findall(r"\S+", line):
                start = self.text.index("end-1c")
                self.text.insert("end", token + " ")
                tag = f"word{self.text.index('end-1c').replace('.', '_')}"
                self.text.tag_add(tag, start, f"{start}+{len(token)}c")
                self.text.tag_bind(tag, "<Double-Button-1>", lambda _event, word=token: self.app.lookup(word))
            self.text.insert("end", "\n")
        self.text.configure(state="disabled")
        ratio = stories.target_ratio(result.lines, self.known_words(), result.target_words)
        self.note.configure(text=f"{result.note}  ·  Target-word share: {ratio * 100:.0f}%.")
        self.targets.configure(text="Target words: " + (", ".join(result.target_words) or "(none)"))

    def play(self) -> None:
        if self.current is None:
            self.note.configure(text="Generate a story first.")
            return
        self.app.speak(" ".join(self.current.lines))

    def set_busy(self, busy: bool) -> None:
        self.make_button.state(["disabled"] if busy else ["!disabled"])


__all__ = ["StoryView"]
