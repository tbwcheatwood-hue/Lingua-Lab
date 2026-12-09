"""Word lookup: offline dictionary first, local model only when asked."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from engine import tutor


class LookupDialog(tk.Toplevel):
    """Look up a word without blocking the lesson.

    The offline dictionary pack answers instantly. The local model is optional
    and runs only when the learner asks for contextual grammar, so a lookup works
    with no server at all.
    """

    def __init__(self, app, phrase: str = "", context: str = "") -> None:
        super().__init__(app.root)
        self.app = app
        self.context = context
        self.phrase = tk.StringVar(value=phrase)
        self.entry = None
        self.reply = None
        self.phrase_value = " ".join((phrase or "").split())[:120]
        self.title("Look up a word or phrase")
        self.transient(app.root)
        self.geometry("600x520")
        self.minsize(500, 440)
        self.configure(bg=app.palette.bg)
        self._build()
        self.bind("<Escape>", lambda _: self.destroy())
        if phrase:
            self.after(50, self.lookup)

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        kit.label(body, f"Look up in {self.app.active_language}", 16, weight="bold").pack(anchor="w")
        kit.label(
            body,
            "Select text in a reply or example, or type a word. The offline dictionary answers first; "
            "the local model is optional and adds contextual grammar.",
            9,
            palette.muted,
            wraplength=540,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))

        row = ttk.Frame(body)
        row.pack(fill="x")
        entry = ttk.Entry(row, textvariable=self.phrase)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.lookup())
        entry.focus_set()
        kit.button(row, "Look up", self.lookup, True).pack(side="left", padx=(6, 0))
        self.model_button = kit.button(row, "Ask local model", self.ask_model)
        self.model_button.pack(side="left", padx=(6, 0))

        self.result = tk.Text(
            body,
            wrap="word",
            height=11,
            font=(kit.family, 11),
            bg=palette.card,
            fg=palette.ink,
            padx=10,
            pady=8,
            relief="flat",
            highlightbackground=palette.border,
            highlightthickness=1,
            state="disabled",
        )
        self.result.pack(fill="both", expand=True, pady=(10, 6))

        badges = ttk.Frame(body)
        badges.pack(fill="x", pady=(0, 6))
        self.frequency = kit.label(badges, "", 9, palette.muted)
        self.frequency.pack(side="left")
        self.status = kit.label(badges, "", 9, palette.muted)
        self.status.pack(side="right")

        status_row = ttk.Frame(body)
        status_row.pack(fill="x", pady=(0, 6))
        kit.label(status_row, "KNOWN WORD", 9, palette.muted, weight="bold").pack(side="left", padx=(0, 8))
        for value, label in (("unknown", "Unknown"), ("learning", "Learning"), ("known", "Known")):
            kit.button(status_row, label, lambda chosen=value: self.set_status(chosen)).pack(side="left", padx=(0, 6))

        self.flag = kit.label(body, "", 9, palette.muted, anchor="w", wraplength=540, justify="left")
        self.flag.pack(fill="x", pady=(0, 8))
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.add_button = kit.button(actions, "Add to Deck", self.add_to_deck)
        self.add_button.pack(side="right")
        self.add_button.state(["disabled"])
        kit.button(actions, "Close", self.destroy).pack(side="right", padx=6)
        self.model_button.state(["!disabled"] if self.app.model.get().strip() else ["disabled"])
        self.refresh_status()

    # -- helpers -----------------------------------------------------------
    def set_result(self, text: str, flag: str = "") -> None:
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        self.result.insert("end", text)
        self.result.configure(state="disabled")
        self.flag.configure(text=flag)

    def refresh_status(self) -> None:
        if not self.phrase_value:
            self.status.configure(text="")
            self.frequency.configure(text="")
            return
        mode = self.app.word_status(self.phrase_value)
        self.status.configure(text=f"Status: {mode}")
        self.frequency.configure(text=self.app.word_badge(self.phrase_value))

    def lookup(self) -> None:
        self.phrase_value = " ".join(self.phrase.get().split())[:120]
        if not self.phrase_value:
            self.set_result("Type a word or phrase first, or select text in a reply.")
            return
        self.reply = None
        self.refresh_status()
        self.entry = self.app.dictionary.lookup(self.phrase_value)
        if self.entry is not None:
            parts = [self.entry.display()]
            self.set_result("\n".join(part for part in parts if part), "")
            self.flag.configure(
                text="Offline dictionary result. Definitions come from your local pack, not a model.",
                fg=self.app.palette.muted,
            )
            self.add_button.state(["!disabled"] if self.entry.definitions else ["disabled"])
            if self.app.model.get().strip():
                self.model_button.state(["!disabled"])
            return
        index = self.app.dictionary
        index.load()
        if not index.packs:
            text = (
                f"No offline dictionary pack has an entry for “{self.phrase_value}”, and no pack is loaded.\n\n"
                "Add Yomitan/Wiktionary JSON, StarDict or SQLite packs in Connection → Offline packs. "
                "Offline practice still works without one."
            )
        else:
            text = f"No entry for “{self.phrase_value}” in {len(index.packs)} offline pack(s)."
        if self.app.model.get().strip():
            text += "\n\nUse Ask local model for a model-generated definition. Check it with a dictionary."
        else:
            text += "\nNo model is configured, so there is no model definition to show."
        self.set_result(text)
        self.flag.configure(text="")
        self.add_button.state(["disabled"])
        self.model_button.state(["!disabled"] if self.app.model.get().strip() else ["disabled"])

    def ask_model(self) -> None:
        if self.app.busy:
            return
        phrase = self.phrase_value or " ".join(self.phrase.get().split())[:120]
        if not phrase:
            self.set_result("Type a word or phrase first.")
            return
        if not self.app.model.get().strip():
            self.set_result("No model is configured. Set one up in Connection, or use an offline dictionary pack.")
            return
        engine, base, token, model = (*self.app.current_server(), self.app.model.get())
        language, level = self.app.active_language, self.app.level.get()
        self.set_result("Asking the local model…")
        self.flag.configure(text="Model-generated definition. Check it with a dictionary.", fg=self.app.palette.muted)

        def done(reply, error):
            if not self.winfo_exists():
                return
            if error:
                self.set_result(error)
                return
            self.reply = reply
            blocks = []
            if self.entry is not None:
                blocks.append(self.entry.display())
            blocks.append(reply.display())
            self.set_result("\n\n".join(blocks))
            self.flag.configure(
                text=(
                    "Model-generated definition below the offline entry. Check it with a dictionary."
                    if self.entry
                    else "Model-generated definition. Check it with a dictionary."
                ),
                fg=self.app.palette.muted,
            )
            if (self.entry and self.entry.definitions) or (reply.data and reply.data.get("meaning") and reply.data.get("term")):
                self.add_button.state(["!disabled"])

        self.app.run_job(
            lambda: tutor.breakdown(engine, base, token, model, language, level, phrase, self.context),
            done,
            label="lookup",
        )

    def set_status(self, status: str) -> None:
        if not self.phrase_value:
            return
        try:
            stored = self.app.set_word_status(self.phrase_value, status)
        except ValueError as exc:
            self.flag.configure(text=str(exc), fg=self.app.palette.red)
            return
        self.refresh_status()
        self.flag.configure(text=f"Marked “{self.phrase_value}” as {stored}.", fg=self.app.palette.green)

    def add_to_deck(self) -> None:
        if self.entry is not None and self.entry.definitions:
            front, back = self.entry.meaning(), self.entry.term
        elif self.reply is not None and self.reply.data:
            front = self.reply.data.get("meaning", "")
            back = self.reply.data.get("term", "")
        else:
            messagebox.showerror("Add to Deck", "There is no definition to add yet.", parent=self)
            return
        added = self.app.add_card(front=front, back=back, tag="lookup")
        if added:
            self.flag.configure(text="Added to the Imported deck as a flashcard.", fg=self.app.palette.green)
        else:
            self.flag.configure(text="That card is already in your deck.", fg=self.app.palette.muted)


__all__ = ["LookupDialog"]
