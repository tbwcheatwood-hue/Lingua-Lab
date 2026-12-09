"""The progress dashboard."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk

from core.decks import DEFAULT_LANGUAGE
from core.storage import local_day, timestamp_for

ALL_LANGUAGES = "All languages"
ALL_DECKS = "All decks"


class ProgressView:
    """Due today, streak, accuracy over time and the weakest cards."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self._build()
        self.refresh()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "Your progress", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Counts use your local calendar day. Accuracy is the share of reviews you answered "
            "Hard, Good or Easy; Again counts as a miss.",
            10,
            palette.muted,
            wraplength=680,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        filters = ttk.Frame(p)
        filters.pack(fill="x", pady=(0, 8))
        kit.label(filters, "LANGUAGE", 9, palette.muted, weight="bold").pack(side="left", padx=(0, 6))
        self.language = tk.StringVar(value=ALL_LANGUAGES)
        self.language_box = kit.combo(
            filters, self.language, (ALL_LANGUAGES, *self.app.catalog.languages()), 26, self.refresh
        )
        self.language_box.pack(side="left")
        kit.label(filters, "DECK", 9, palette.muted, weight="bold").pack(side="left", padx=(12, 6))
        self.deck = tk.StringVar(value=ALL_DECKS)
        self.deck_box = kit.combo(filters, self.deck, (ALL_DECKS,), 18, self.refresh)
        self.deck_box.pack(side="left")

        self.summary = kit.label(p, "", 12, palette.ink, anchor="w", justify="left", wraplength=680)
        self.summary.pack(fill="x", pady=(4, 10))

        self.canvas = tk.Canvas(p, height=78, bg=self.app.palette.card, highlightthickness=1,
                                highlightbackground=palette.border)
        self.canvas.pack(fill="x", pady=(0, 10))
        self.canvas.bind("<Configure>", lambda _: self.draw_chart())

        weak_row = ttk.Frame(p)
        weak_row.pack(fill="x")
        kit.label(weak_row, "Weakest cards", 13, weight="bold").pack(side="left")
        self.weak_button = kit.button(weak_row, "Review weakest", self.app.review_weakest)
        self.weak_button.pack(side="right")
        self.weak = kit.label(p, "", 10, palette.muted, anchor="w", justify="left", wraplength=680)
        self.weak.pack(fill="x", pady=(3, 6))
        self.weak_list = tk.Text(
            p,
            height=7,
            wrap="word",
            font=(kit.family, 10),
            bg=palette.card,
            fg=palette.ink,
            padx=10,
            pady=8,
            relief="flat",
            highlightbackground=palette.border,
            highlightthickness=1,
            state="disabled",
        )
        self.weak_list.pack(fill="both", expand=True)
        self.empty = kit.label(p, "", 10, palette.muted, anchor="w", justify="left", wraplength=680)
        self.empty.pack(fill="x", pady=(8, 0))

    # -- filters -----------------------------------------------------------
    def _languages(self) -> list[str]:
        if self.language.get() == ALL_LANGUAGES:
            return list(self.app.catalog.languages())
        return [self.language.get()]

    def _topics(self, language: str) -> list[str]:
        return [self.deck.get()] if self.deck.get() not in ("", ALL_DECKS) else list(self.app.session.topics(language))

    def scope_cards(self) -> list:
        cards = []
        for language in self._languages():
            for topic in self._topics(language):
                cards.extend(self.app.session.cards(language, topic))
        return cards

    def _update_deck_filter(self) -> None:
        language = self.language.get()
        if language == ALL_LANGUAGES:
            self.deck_box.configure(values=(ALL_DECKS,))
            self.deck.set(ALL_DECKS)
            return
        values = (ALL_DECKS, *self.app.session.topics(language))
        self.deck_box.configure(values=values)
        if self.deck.get() not in values:
            self.deck.set(ALL_DECKS)

    # -- data --------------------------------------------------------------
    def refresh(self) -> None:
        self._update_deck_filter()
        store = self.app.store
        now = self.app.clock()
        states = store.states()
        cards = self.scope_cards()
        # Due today means due before the next local midnight, including DST.
        from datetime import date, timedelta

        end_of_day = timestamp_for((date.fromisoformat(local_day(now)) + timedelta(days=1)).isoformat())
        due = sum(int(states.get(card.id, {}).get("due", 0)) < end_of_day for card in cards)
        streak = store.streak()
        all_accuracy = store.accuracy(self._languages()[0] if len(self._languages()) == 1 else None)
        timeline = store.accuracy_over_time(30)
        recent = [item for item in timeline if item["reviews"]]
        week = [item for item in recent[-7:]]
        week_reviews = sum(item["reviews"] for item in week)
        week_correct = sum(item["correct"] for item in week)
        reviews = store.review_count()
        languages = self._languages()
        known = store.known_count(languages[0] if len(languages) == 1 else None)

        parts = [
            f"{due} due today",
            f"Streak: {streak} day{'s' if streak != 1 else ''}",
            f"{known} known word{'s' if known != 1 else ''}",
        ]
        if all_accuracy is not None:
            parts.append(f"Accuracy: {all_accuracy * 100:.0f}% all time")
        if week_reviews:
            parts.append(f"{week_correct / week_reviews * 100:.0f}% in the last {len(week)} study day(s)")
        parts.append(f"{reviews} review{'s' if reviews != 1 else ''} recorded")
        self.summary.configure(text="  ·  ".join(parts))

        self.draw_chart(timeline)

        weakest = store.weakest_cards(
            language=self._languages()[0] if len(self._languages()) == 1 else None,
            limit=200,
        )
        by_id = {card.id: card for card in cards}
        rows = []
        for item in weakest:
            if item["card_id"] not in by_id:
                continue
            card = by_id[item["card_id"]]
            rows.append(
                f"{card.front}  →  {card.back}   "
                f"{item['accuracy'] * 100:.0f}% over {item['reviews']} review(s)"
            )
        rows = rows[:10]
        self.weak_list.configure(state="normal")
        self.weak_list.delete("1.0", "end")
        self.weak_list.insert("end", "\n".join(rows))
        self.weak_list.configure(state="disabled")
        self.weak.configure(text="Cards with the lowest share of correct answers." if rows else "")

        if not rows:
            self.empty.configure(
                text="No cards to rank yet. Review a few cards and the weakest ones appear here. "
                "The chart fills in as you study."
            )
        elif not recent:
            self.empty.configure(text="No reviews in the last 30 days, so the chart is empty.")
        else:
            self.empty.configure(text="")

    def draw_chart(self, timeline=None) -> None:
        self.canvas.delete("all")
        if timeline is None:
            timeline = self.app.store.accuracy_over_time(30)
        width = max(self.canvas.winfo_width(), 320)
        height = max(self.canvas.winfo_height(), 78)
        pad = 12
        active = [item for item in timeline if item["reviews"]]
        if not active:
            self.canvas.create_text(
                pad, height / 2, anchor="w", text="No reviews yet. Your accuracy over time will appear here.",
                fill=self.app.palette.muted, font=(self.app.family, 10),
            )
            return
        count = len(timeline)
        slot = (width - pad * 2) / max(count, 1)
        bar_width = max(2, slot * 0.7)
        baseline = height - pad
        usable = height - pad * 2
        for index, item in enumerate(timeline):
            left = pad + index * slot
            height_px = item["accuracy"] * usable if item["reviews"] else 0
            colour = self.app.palette.green if item["accuracy"] >= 0.8 else (
                "#b8862b" if item["accuracy"] >= 0.6 else self.app.palette.red
            )
            if item["reviews"]:
                self.canvas.create_rectangle(
                    left, baseline - height_px, left + bar_width, baseline, fill=colour, outline=""
                )
            elif index % 5 == 0:
                self.canvas.create_line(left, baseline, left + bar_width, baseline, fill=self.app.palette.border)
        self.canvas.create_text(
            pad, pad - 2, anchor="nw",
            text=f"Accuracy, last {count} days (each bar is one study day)",
            fill=self.app.palette.muted, font=(self.app.family, 8),
        )
        if active:
            last = active[-1]
            self.canvas.create_text(
                width - pad, pad - 2, anchor="ne",
                text=f"{last['day']}: {last['accuracy'] * 100:.0f}% of {last['reviews']}",
                fill=self.app.palette.muted, font=(self.app.family, 8),
            )


__all__ = ["ProgressView", "ALL_DECKS", "ALL_LANGUAGES"]
