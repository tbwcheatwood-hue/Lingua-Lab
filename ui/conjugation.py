"""The rapid-fire conjugation trainer."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.conjugation import PRONOUNS, TENSES, check_conjugation
from core.textnorm import fold_accents

PATTERNS = ("All verbs", "Regular only", "Irregular only")
PATTERN_VALUES = {"All verbs": "all", "Regular only": "regular", "Irregular only": "irregular"}
TENSE_VALUES = {label: key for key, label in TENSES.items()}


class ConjugationView:
    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.question: dict | None = None
        self.correct = 0
        self.asked = 0
        self._build()
        self.start()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "Conjugation trainer", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Type the verb form for the tense, mood and pronoun. Enter checks. Accents are required, "
            "because hablo, hablé and hable are different forms.",
            10,
            palette.muted,
            wraplength=700,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        filters = ttk.Frame(p)
        filters.pack(fill="x", pady=(0, 8))
        self.tense = tk.StringVar(value=TENSES["present"])
        self.pronoun = tk.StringVar(value="All pronouns")
        self.pattern = tk.StringVar(value=PATTERNS[0])
        for label, variable, values, width in (
            ("TENSE", self.tense, tuple(TENSES.values()), 14),
            ("PRONOUN", self.pronoun, ("All pronouns", *PRONOUNS), 22),
            ("VERBS", self.pattern, PATTERNS, 15),
        ):
            kit.label(filters, label, 9, palette.muted, weight="bold").pack(side="left", padx=(0, 6))
            box = kit.combo(filters, variable, values, width, self.start)
            box.pack(side="left", padx=(0, 12))

        self.card = ttk.Frame(p, padding=(18, 14), style="Card.TFrame")
        self.card.pack(fill="both", expand=True, pady=(4, 6))
        self.tag = kit.label(self.card, "", 9, palette.green, palette.card, "bold", anchor="w")
        self.tag.pack(fill="x")
        self.prompt = kit.label(self.card, "", 22, palette.ink, palette.card, "bold", wraplength=660, justify="left", anchor="w")
        self.prompt.pack(fill="x", pady=(6, 8))
        entry_row = ttk.Frame(self.card, style="Card.TFrame")
        entry_row.pack(fill="x")
        self.entry_var = tk.StringVar()
        self.entry = ttk.Entry(entry_row, textvariable=self.entry_var, width=34)
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _: self.check())
        self.check_button = kit.button(entry_row, "Check", self.check, True)
        self.check_button.pack(side="left", padx=6)
        self.next_button = kit.button(entry_row, "Next", self.start)
        self.next_button.pack(side="left")
        self.feedback = kit.label(self.card, "", 12, palette.ink, palette.card, wraplength=650, justify="left", anchor="w")
        self.feedback.pack(fill="x", pady=(10, 0))
        self.score = kit.label(p, "", 10, palette.muted, anchor="w")
        self.score.pack(fill="x", pady=(4, 0))

    def start(self) -> None:
        self.entry_var.set("")
        self.feedback.configure(text="")
        self.check_button.state(["!disabled"])
        self.entry.state(["!disabled"])
        try:
            self.question = self.app.conjugator.question(
                TENSE_VALUES.get(self.tense.get(), "present"),
                None if self.pronoun.get() == "All pronouns" else self.pronoun.get(),
                PATTERN_VALUES.get(self.pattern.get(), "all"),
            )
        except ValueError as exc:
            self.prompt.configure(text=str(exc))
            self.check_button.state(["disabled"])
            return
        self.tag.configure(text=("REGULAR" if self.question["regular"] else "IRREGULAR") + "  ·  " + self.question["tense_label"])
        self.prompt.configure(text=f"{self.question['infinitive']} ({self.question['meaning']})  ·  {self.question['pronoun']}")
        self.entry.focus_set()
        self.score.configure(text=f"Score: {self.correct} / {self.asked}" if self.asked else "Score: not started")

    def check(self) -> None:
        if self.question is None:
            return
        result = check_conjugation(self.entry_var.get(), self.question)
        self.asked += 1
        self.correct += int(result["ok"])
        self.check_button.state(["disabled"])
        self.entry.state(["disabled"])
        if result["ok"]:
            colour, text = self.app.palette.green, "Correct."
        elif result["accent_only"]:
            colour, text = "#b8862b", result["message"]
        else:
            colour, text = self.app.palette.red, result["message"]
        self.feedback.configure(text=text, fg=colour)
        self.score.configure(text=f"Score: {self.correct} / {self.asked}")
        if self.entry_var.get() != result["expected"]:
            self.feedback.configure(text=f"{text}\nYou wrote: {self.entry_var.get() or '(nothing)'}")

    def set_busy(self, busy: bool) -> None:
        pass


__all__ = ["ConjugationView"]
