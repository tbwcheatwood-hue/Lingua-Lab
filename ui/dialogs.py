"""Modal dialogs for importing cards."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from core.exchange import ImportPreview, commit_import, preview_csv
from engine import tutor

STATUS_MARK = {"ok": "✓", "duplicate": "=", "invalid": "!"}


class ImportDialog(tk.Toplevel):
    """Preview an import, adjust the CSV mapping, then commit it."""

    def __init__(self, app, preview: ImportPreview, language: str, existing=(), on_commit=None, reimport: bool = False):
        super().__init__(app.root)
        self.app = app
        self.preview = preview
        self.language = language
        self.existing = list(existing)
        self.on_commit = on_commit
        self.reimport = reimport
        self.policy = tk.StringVar(value="skip")
        self.front_column = tk.StringVar(value=str(preview.mapping.get("front", "")))
        self.back_column = tk.StringVar(value=str(preview.mapping.get("back", "")))

        self.title("Import cards")
        self.configure(bg=app.palette.bg)
        self.transient(app.root)
        self.geometry("720x560")
        self.minsize(620, 480)
        self._build()
        self.refresh()
        self.grab_set()
        self.bind("<Escape>", lambda _: self.destroy())
        self.wait_visibility()

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        kit.label(body, f"Import from {self.preview.kind.upper()}", 18, weight="bold").pack(anchor="w")
        kit.label(body, self.preview.path.name, 10, palette.muted).pack(anchor="w")
        kit.label(body, f"Target language: {self.language}", 10, palette.muted).pack(anchor="w", pady=(2, 8))

        if self.preview.kind == "csv" and len(self.preview.columns) >= 2:
            mapping_row = ttk.Frame(body)
            mapping_row.pack(fill="x", pady=(0, 8))
            kit.label(mapping_row, "FRONT COLUMN", 9, palette.muted, weight="bold").pack(side="left")
            ttk.Combobox(
                mapping_row,
                textvariable=self.front_column,
                values=list(self.preview.columns),
                state="readonly",
                width=18,
            ).pack(side="left", padx=(4, 12))
            kit.label(mapping_row, "BACK COLUMN", 9, palette.muted, weight="bold").pack(side="left")
            ttk.Combobox(
                mapping_row,
                textvariable=self.back_column,
                values=list(self.preview.columns),
                state="readonly",
                width=18,
            ).pack(side="left", padx=(4, 12))
            kit.button(mapping_row, "Re-read", self.change_mapping).pack(side="left")

        self.summary = kit.label(body, "", 11, palette.ink, anchor="w")
        self.summary.pack(fill="x")

        pane = ttk.Frame(body)
        pane.pack(fill="both", expand=True, pady=(6, 8))
        self.rows = tk.Text(
            pane,
            wrap="none",
            height=12,
            font=(kit.family, 10),
            bg=palette.card,
            fg=palette.ink,
            padx=8,
            pady=6,
            relief="flat",
            highlightbackground=palette.border,
            highlightthickness=1,
            state="disabled",
        )
        scroll = ttk.Scrollbar(pane, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        self.rows.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        policy = ttk.Frame(body)
        policy.pack(fill="x", pady=(0, 8))
        kit.label(policy, "DUPLICATES", 9, palette.muted, weight="bold").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(
            policy, text="Skip duplicates", value="skip", variable=self.policy, command=self.refresh
        ).pack(side="left")
        ttk.Radiobutton(
            policy, text="Merge: update the stored copy", value="merge", variable=self.policy, command=self.refresh
        ).pack(side="left", padx=(10, 0))

        topic_row = ttk.Frame(body)
        topic_row.pack(fill="x", pady=(0, 8))
        kit.label(topic_row, "TOPIC", 9, palette.muted, weight="bold").pack(side="left", padx=(0, 8))
        self.topic = tk.StringVar(value="Imported")
        ttk.Entry(topic_row, textvariable=self.topic, width=28).pack(side="left")

        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.commit_button = kit.button(actions, "Import", self.commit, True)
        self.commit_button.pack(side="right")
        kit.button(actions, "Cancel", self.destroy).pack(side="right", padx=8)
        kit.label(
            body,
            "HTML is reduced to plain text. Card templates and scripts are never run. "
            "Only the accepted rows are written, in one transaction.",
            9,
            palette.muted,
            wraplength=660,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(10, 0))

    # -- state -------------------------------------------------------------
    def refresh(self) -> None:
        rows = self.preview.importable(self.policy.get())
        self.summary.configure(text=f"{self.preview.summary()}  ·  will import {len(rows)}")
        self.commit_button.configure(text=f"Import {len(rows)} card(s)")
        self.commit_button.state(["!disabled"] if rows else ["disabled"])
        self.rows.configure(state="normal")
        self.rows.delete("1.0", "end")
        for row in self.preview.rows[:200]:
            mark = STATUS_MARK.get(row.status, "?")
            reason = f"  ({row.reason})" if row.reason else ""
            self.rows.insert("end", f"{mark} {row.line:>4}  {row.front}  →  {row.back}{reason}\n")
        if len(self.preview.rows) > 200:
            self.rows.insert("end", f"… {len(self.preview.rows) - 200} more rows\n")
        for reason in self.preview.warnings[:5]:
            self.rows.insert("end", f"! {reason}\n")
        self.rows.configure(state="disabled")

    def change_mapping(self) -> None:
        mapping = {"front": self.front_column.get(), "back": self.back_column.get()}
        try:
            self.preview = preview_csv(self.preview.path, mapping, existing=self.existing)
        except ValueError as exc:
            messagebox.showerror("Column mapping", str(exc), parent=self)
            return
        self.refresh()

    def commit(self) -> None:
        topic = " ".join(self.topic.get().split())[:60] or "Imported"
        try:
            result = commit_import(
                self.app.store,
                self.preview,
                self.language,
                topic,
                policy=self.policy.get(),
                source=self.preview.path.name,
            )
        except (ValueError, OSError) as exc:
            messagebox.showerror("Import failed", str(exc), parent=self)
            return
        self.grab_release()
        self.destroy()
        if self.on_commit is not None:
            self.on_commit(result)


class LookupDialog(tk.Toplevel):
    """Look up a selected word or phrase without blocking the lesson."""

    def __init__(self, app, phrase: str = "", context: str = "") -> None:
        super().__init__(app.root)
        self.app = app
        self.context = context
        self.reply = None
        self.title("Look up a word or phrase")
        self.transient(app.root)
        self.geometry("560x430")
        self.minsize(460, 360)
        self.configure(bg=app.palette.bg)
        self.phrase = tk.StringVar(value=phrase)
        self._build()
        self.bind("<Escape>", lambda _: self.destroy())
        if phrase:
            self.after(50, self.lookup)

    def _build(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        kit.label(body, f"Look up in {self.app.active_language}", 16, weight="bold").pack(anchor="w")
        kit.label(
            body,
            "Select text in a tutor reply, or type a word or phrase. Lookup runs beside the lesson; "
            "you can keep studying while it loads.",
            9,
            palette.muted,
            wraplength=500,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(body)
        row.pack(fill="x")
        entry = ttk.Entry(row, textvariable=self.phrase)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.lookup())
        entry.focus_set()
        self.lookup_button = kit.button(row, "Look up", self.lookup, True)
        self.lookup_button.pack(side="left", padx=(6, 0))
        self.result = tk.Text(
            body,
            wrap="word",
            height=10,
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
        self.flag = kit.label(body, "", 9, palette.muted, anchor="w", wraplength=500, justify="left")
        self.flag.pack(fill="x", pady=(0, 8))
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.add_button = kit.button(actions, "Add to Deck", self.add_to_deck)
        self.add_button.pack(side="right")
        self.add_button.state(["disabled"])
        kit.button(actions, "Close", self.destroy).pack(side="right", padx=6)

    def set_result(self, text: str, flag: str = "") -> None:
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        self.result.insert("end", text)
        self.result.configure(state="disabled")
        self.flag.configure(text=flag)

    def lookup(self) -> None:
        phrase = " ".join(self.phrase.get().split())[:120]
        if not phrase:
            self.set_result("Type a word or phrase first, or select text in a reply.")
            return
        if not self.app.model.get().strip():
            self.set_result(
                "No model is configured, so there is no definition to show.\n\n"
                "Offline practice, flashcards and quizzes still work without one. "
                "Set up a local model in Connection if you want contextual explanations."
            )
            self.add_button.state(["disabled"])
            return
        engine, base, token, model = (*self.app.current_server(), self.app.model.get())
        language, level = self.app.active_language, self.app.level.get()
        self.set_result("Looking up…")
        self.flag.configure(text="Model-generated definition. Check it with a dictionary.", fg=self.app.palette.muted)
        self.add_button.state(["disabled"])

        def done(reply, error):
            if error:
                self.set_result(error)
                return
            self.reply = reply
            flag = (
                "Model-generated definition. Check it with a dictionary."
                if reply.structured
                else "The model did not use the structured format; this is its plain reply. Check it with a dictionary."
            )
            self.set_result(reply.display(), flag)
            if reply.data and reply.data.get("meaning") and reply.data.get("term"):
                self.add_button.state(["!disabled"])

        self.app.run_job(
            lambda: tutor.breakdown(engine, base, token, model, language, level, phrase, self.context),
            done,
            label="lookup",
        )

    def add_to_deck(self) -> None:
        data = self.reply.data if self.reply else None
        if not data or not data.get("meaning") or not data.get("term"):
            messagebox.showerror("Add to Deck", "There is no definition to add yet.", parent=self)
            return
        added = self.app.add_card(front=data["meaning"], back=data["term"], tag="lookup")
        if added:
            self.flag.configure(text="Added to the Imported deck as a flashcard.", fg=self.app.palette.green)
        else:
            self.flag.configure(text="That card is already in your deck.", fg=self.app.palette.muted)


__all__ = ["ImportDialog", "LookupDialog"]
