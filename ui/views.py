"""The tutor, practice and connection views."""
from __future__ import annotations

import random
import tkinter as tk
from tkinter import messagebox, ttk

from core.decks import NOTES
from core.scheduler import Rating
from engine.prompts import MODES, SCENARIOS, instruction
from engine.providers import ENGINES, TutorError, chat, models

HINT = {
    "Conversation": "Say hello in your target language, or click Start with AI for an opening question.",
    "Role-play": "Scenario: {scenario}. Start with AI or write your first line to begin.",
    "Correct my writing": "Paste or type a sentence or short paragraph. The tutor will suggest a natural rewrite and explain what changed.",
}


class TutorView:
    """Chat with the local tutor."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self._build()
        self.render()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 10))
        self.mode_box = kit.combo(row, self.app.mode, MODES, 18, self.app.change_context)
        self.mode_box.pack(side="left")
        self.scene_box = kit.combo(row, self.app.scenario, SCENARIOS, 21, self.app.change_context)
        self.scene_box.pack(side="left", padx=(8, 0))
        self.clear_button = kit.button(row, "New chat", self.new_chat)
        self.clear_button.pack(side="right")
        self.start_button = kit.button(row, "Start with AI", self.start_chat)
        self.start_button.pack(side="right", padx=6)

        reading = ttk.Frame(p)
        reading.pack(fill="both", expand=True)
        self.transcript = kit.reading_pane(reading, 9, 12)
        scroll = ttk.Scrollbar(reading, orient="vertical", command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scroll.set)
        self.transcript.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.transcript.tag_configure("head", foreground=self.app.palette.green, font=(kit.family, 9, "bold"), spacing1=6)
        self.transcript.tag_configure("body", spacing3=9)

        self.status = kit.label(p, "Ready", fg=self.app.palette.muted, anchor="w", justify="left", wraplength=680)
        self.status.pack(fill="x", pady=(8, 5))

        composer = ttk.Frame(p)
        composer.pack(fill="x")
        self.draft = tk.Text(
            composer,
            height=3,
            wrap="word",
            font=(kit.family, 12),
            bg=self.app.palette.card,
            fg=self.app.palette.ink,
            padx=8,
            pady=6,
            highlightbackground=self.app.palette.border,
            highlightthickness=1,
            relief="flat",
            undo=True,
        )
        self.draft.pack(side="left", expand=True, fill="x")
        self.draft.bind("<Control-Return>", lambda _: self.send() or "break")
        if self.app.is_mac:
            self.draft.bind("<Command-Return>", lambda _: self.send() or "break")
        self.send_button = kit.button(composer, "Send", self.send, True)
        self.send_button.pack(side="right", padx=(8, 0))
        kit.label(
            p,
            "Type a reply or paste text from your dictation app. Ctrl / ⌘ + Enter sends.",
            9,
            self.app.palette.muted,
        ).pack(anchor="w", pady=(6, 0))

    def render(self) -> None:
        app = self.app
        w = self.transcript
        w.configure(state="normal")
        w.delete("1.0", "end")
        history = app.messages.get(app.key(), [])
        if not history:
            w.insert("end", f"{app.mode.get().upper()} · {app.active_language}\n", "head")
            hint = HINT[app.mode.get()].format(scenario=app.scenario.get())
            w.insert(
                "end",
                hint + "\n\nSet up LM Studio or Ollama in Connection first. Offline practice doesn’t need a model.\n",
                "body",
            )
        for role, value in history:
            w.insert("end", ("YOU" if role == "user" else "TUTOR") + "\n", "head")
            w.insert("end", value + "\n", "body")
        w.configure(state="disabled")
        w.see("end")

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, fg=self.app.palette.red if error else self.app.palette.muted)

    def set_busy(self, busy: bool) -> None:
        state = ["disabled"] if busy else ["!disabled"]
        for widget in (self.send_button, self.start_button, self.clear_button):
            widget.state(state)

    def new_chat(self) -> None:
        if self.app.busy:
            return
        if self.app.messages.get(self.app.key()) and not messagebox.askyesno(
            "New chat", "Clear this conversation? Your offline progress will stay.", parent=self.app.root
        ):
            return
        self.app.messages.pop(self.app.key(), None)
        self.render()
        self.set_status("Ready for a new conversation.")

    def start_chat(self) -> None:
        if self.app.mode.get() == "Role-play":
            starter = f"Start the {self.app.scenario.get()} role-play. Say the first line in character."
        elif self.app.mode.get() == "Correct my writing":
            starter = "Give me one short writing prompt in the target language."
        else:
            starter = "Start our practice conversation with one short opening question."
        self.send(starter)

    def send(self, starter: str | None = None) -> None:
        app = self.app
        if app.busy:
            return
        value = starter or self.draft.get("1.0", "end-1c").strip()
        if not value:
            return
        if len(value) > 5000:
            self.set_status("Please keep each message under 5,000 characters.", error=True)
            return
        if not app.model.get().strip():
            self.set_status("Pick a model in the Connection tab first.", error=True)
            app.tabs.select(app.connect_panel)
            app.connect.conn_note.configure(text="Refresh models and choose a chat or instruct model.", fg=app.palette.red)
            return
        key = app.key()
        system = instruction(*key)
        prior = app.messages.get(key, [])
        updated = [*prior, ("user", value)]
        args = (*app.current_server(), app.model.get(), system, updated)
        app.messages[key] = updated
        self.render()
        if starter is None:
            self.draft.delete("1.0", "end")
        self.set_status(f"Waiting for {args[0]}… First replies can take a little longer.")

        def done(result, error):
            if error:
                app.messages[key] = prior
                if app.key() == key:
                    self.render()
                    if starter is None and not self.draft.get("1.0", "end-1c").strip():
                        self.draft.insert("1.0", value)
                self.set_status(error, error=True)
                return
            app.messages[key] = [*updated, ("assistant", result)][-40:]
            app.session.bump_ai_replies(key[0])
            if app.key() == key:
                self.render()
            app.practice.update_progress()
            self.set_status("Ready")

        app.run_job(lambda: chat(*args), done, label="chat")


class PracticeView:
    """Offline flashcards, quizzes and the four review answers."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.pile: list = []
        self.card_index = 0
        self.due_count = 0
        self.quiz: list = []
        self.q_index = 0
        self.q_score = 0
        self._build()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 8))
        self.topic_box = kit.combo(row, self.app.topic, (), 16, self.reset)
        self.topic_box.pack(side="left")
        self.cards_button = kit.button(row, "Flashcards", self.reset)
        self.cards_button.pack(side="left", padx=7)
        self.quiz_button = kit.button(row, "Quick quiz", self.start_quiz, True)
        self.quiz_button.pack(side="left")
        self.progress_label = kit.label(p, "", 10, palette.muted, anchor="w")
        self.progress_label.pack(fill="x", pady=(3, 12))

        self.study_card = ttk.Frame(p, padding=(22, 17), style="Card.TFrame")
        self.study_card.pack(fill="both", expand=True)
        self.card_tag = kit.label(self.study_card, "", 10, palette.green, palette.card, "bold", anchor="w")
        self.card_tag.pack(fill="x")
        self.front = kit.label(self.study_card, "", 25, palette.ink, palette.card, "bold", wraplength=650, justify="left", anchor="w")
        self.front.pack(fill="x", pady=(6, 4))
        self.back = kit.label(self.study_card, "", 15, palette.green, palette.card, wraplength=650, justify="left", anchor="w")
        self.back.pack(fill="x")
        self.actions = ttk.Frame(self.study_card, style="Card.TFrame")
        self.actions.pack(fill="x", pady=(10, 0))
        self.note = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=680, justify="left")
        self.note.pack(fill="x", pady=(8, 0))

    # -- data --------------------------------------------------------------
    def update_progress(self) -> None:
        app = self.app
        language = app.active_language
        reviewed = app.session.reviewed_total(language)
        best = app.session.best_quiz(language, app.topic.get())
        replies = app.session.ai_replies(language)
        best_text = f"{best}/6" if best is not None else "not taken"
        self.progress_label.configure(
            text=f"{reviewed} cards in review  ·  Best quiz: {best_text}  ·  {replies} AI replies"
            f"  ·  Scheduler: {app.scheduler_name}"
        )

    # -- flashcards --------------------------------------------------------
    def reset(self) -> None:
        app = self.app
        if not hasattr(app, "session"):
            return
        language = app.active_language
        topic = app.topic.get()
        self.pile = app.session.queue(language, topic)
        self.due_count = app.session.due_count(self.pile)
        self.card_index = 0
        self.update_progress()
        note = app.catalog.note(language) if app.catalog.deck(language) else NOTES.get(
            language, "Practice at your own pace. Cards you miss return sooner."
        )
        self.note.configure(text=note)
        self.show_card()

    def clear_actions(self) -> None:
        for widget in self.actions.winfo_children():
            widget.destroy()

    def show_card(self) -> None:
        palette = self.app.palette
        self.clear_actions()
        self.back.configure(text="")
        self.card_tag.configure(fg=palette.green)
        if not self.pile:
            self.card_tag.configure(text="AI TUTOR AVAILABLE")
            self.front.configure(text="No starter deck for this language")
            self.back.configure(text="Use the AI Tutor tab to practice with your model.")
        elif self.card_index >= len(self.pile):
            self.card_tag.configure(text="ROUND COMPLETE")
            self.front.configure(text="You finished this round.")
            self.back.configure(text="Reviews are saved on this computer. Due cards return to the queue.")
            self.app.kit.button(self.actions, "Review again", self.reset).pack(anchor="w")
        else:
            card = self.pile[self.card_index]
            self.card_tag.configure(
                text=f"FLASHCARD  {self.card_index + 1} / {len(self.pile)}   ·   {self.due_count} DUE AT START"
            )
            self.front.configure(text=card.front)
            self.app.kit.button(self.actions, "Reveal translation", self.reveal, True).pack(anchor="w")

    def reveal(self) -> None:
        card = self.pile[self.card_index]
        self.back.configure(text=card.back)
        self.clear_actions()
        for rating in (Rating.AGAIN, Rating.HARD, Rating.GOOD, Rating.EASY):
            self.app.kit.button(
                self.actions,
                f"{int(rating)}  {rating.name.title()}",
                lambda r=rating: self.rate(r),
                rating == Rating.GOOD,
            ).pack(side="left", padx=(0, 6))

    def rate(self, rating: Rating) -> None:
        if self.card_index >= len(self.pile):
            return
        card = self.pile[self.card_index]
        self.app.session.rate(card, rating)
        self.update_progress()
        self.card_index += 1
        self.show_card()

    # -- quiz --------------------------------------------------------------
    def start_quiz(self) -> None:
        cards = self.app.session.cards(self.app.active_language, self.app.topic.get())
        if not cards:
            return
        self.quiz = list(cards)
        random.shuffle(self.quiz)
        self.q_index, self.q_score = 0, 0
        self.show_question()

    def show_question(self) -> None:
        self.clear_actions()
        self.back.configure(text="")
        if self.q_index == len(self.quiz):
            topic = self.app.topic.get()
            best = self.app.session.record_quiz(self.app.active_language, topic, self.q_score, len(self.quiz))
            self.update_progress()
            self.card_tag.configure(text="QUIZ COMPLETE")
            self.front.configure(text=f"{self.q_score} out of {len(self.quiz)} correct")
            self.back.configure(text=f"Best score: {best} out of {len(self.quiz)}. Saved on this computer.")
            self.app.kit.button(self.actions, "Try again", self.start_quiz).pack(anchor="w")
            return
        card = self.quiz[self.q_index]
        others = [item.back for item in self.quiz if item.back != card.back]
        options = [card.back, *random.sample(others, min(3, len(others)))]
        random.shuffle(options)
        self.card_tag.configure(text=f"QUICK QUIZ  {self.q_index + 1} / {len(self.quiz)}")
        self.front.configure(text=card.front)
        for choice in options:
            self.app.kit.button(self.actions, choice, lambda c=choice, a=card.back: self.grade(c, a)).pack(fill="x", pady=2)

    def grade(self, choice: str, answer: str) -> None:
        correct = choice == answer
        self.q_score += int(correct)
        self.back.configure(text=("Correct: " if correct else "Not quite. Answer: ") + answer)
        self.clear_actions()
        self.app.kit.button(self.actions, "Next", self.next_question, True).pack(anchor="w")

    def next_question(self) -> None:
        self.q_index += 1
        self.show_question()

    def stop_timers(self) -> None:
        """Speech and audio stops are owned by the speech view in a later phase."""

    def set_busy(self, busy: bool) -> None:
        """Practice does not use the network, so nothing is disabled."""


class ConnectView:
    """Provider and model setup, plus data tools."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self._build()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "Connect your local model", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Choose a provider, start its server, then refresh and select a chat model.",
            11,
            palette.muted,
        ).pack(anchor="w", pady=(3, 12))
        fields = ttk.Frame(p)
        fields.pack(fill="x")
        fields.columnconfigure(1, weight=1)
        self.engine_box = kit.combo(fields, self.app.engine, tuple(ENGINES), 25, self.switch_engine)
        self.model_box = kit.combo(fields, self.app.model, (), 25, self.app.save, edit=True)
        entries = (
            ("PROVIDER", self.engine_box),
            ("SERVER ADDRESS", ttk.Entry(fields, textvariable=self.app.endpoint)),
            ("CHAT MODEL", self.model_box),
            ("TOKEN (OPTIONAL)", ttk.Entry(fields, textvariable=self.app.token, show="*")),
        )
        for i, (name, widget) in enumerate(entries):
            kit.label(fields, name, 9, palette.muted, weight="bold").grid(row=i, column=0, sticky="w", padx=(0, 15), pady=4)
            widget.grid(row=i, column=1, sticky="ew", pady=4)
        row = ttk.Frame(p)
        row.pack(fill="x", pady=10)
        self.scan_button = kit.button(row, "Refresh models", self.scan_models, True)
        self.scan_button.pack(side="left")
        kit.button(row, "Save settings", self.save_connection).pack(side="left", padx=8)
        self.conn_note = kit.label(p, "", 11, palette.muted, anchor="w", wraplength=680, justify="left")
        self.conn_note.pack(fill="x", pady=(0, 8))
        kit.label(
            p,
            "LM Studio: open Developer → Start server.\n"
            "Ollama: start the app or run ollama serve; install a chat model first.\n"
            "By default both connect to this machine. Use a trusted private address for a LAN server.\n"
            "Tokens are kept in memory only. Conversations aren’t saved to disk.",
            10,
            palette.muted,
            anchor="w",
            justify="left",
            wraplength=680,
        ).pack(fill="x")

        ttk.Separator(p).pack(fill="x", pady=(18, 12))
        kit.label(p, "Your data", 15, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Cards and reviews live in a SQLite database in your user data folder. Backups are checked "
            "before they are restored, and contain no tokens or chat transcripts.",
            10,
            palette.muted,
            wraplength=680,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))
        data_row = ttk.Frame(p)
        data_row.pack(fill="x")
        kit.button(data_row, "Import cards…", lambda: self.app.open_import()).pack(side="left")
        kit.button(data_row, "Export deck", self.app.export_deck).pack(side="left", padx=6)
        kit.button(data_row, "Export progress", lambda: self.app.export_progress("json")).pack(side="left")
        kit.button(data_row, "CSV progress", lambda: self.app.export_progress("csv")).pack(side="left", padx=6)
        kit.button(data_row, "Back up now", self.app.make_backup).pack(side="left", padx=(12, 0))
        kit.button(data_row, "Restore…", self.app.restore).pack(side="left", padx=6)
        self.data_note = kit.label(p, "", 10, palette.muted, anchor="w")
        self.data_note.pack(fill="x", pady=(8, 0))

    def load_engine(self, name: str) -> None:
        cfg = self.app.providers.get(name, {})
        self.app.endpoint.set(cfg.get("address", ENGINES[name][0]))
        self.app.model.set(cfg.get("model", ""))
        self.app.token.set(self.app.tokens.get(name, ""))
        self.model_box.configure(values=())
        self.update_badge("Not tested")
        self.conn_note.configure(text=f"Default address: {ENGINES[name][0]}", fg=self.app.palette.muted)

    def save_engine(self, name: str) -> None:
        self.app.providers[name] = {
            "address": self.app.endpoint.get().strip(),
            "model": self.app.model.get().strip(),
        }
        self.app.tokens[name] = self.app.token.get().strip()

    def switch_engine(self) -> None:
        self.save_engine(self.app.last_engine)
        self.app.last_engine = self.app.engine.get()
        self.load_engine(self.app.last_engine)
        self.app.save()

    def update_badge(self, status: str) -> None:
        self.app.link_status = status
        self.app.badge.configure(text=f"{self.app.engine.get()} · {status}")

    def save_connection(self) -> None:
        self.app.save()
        self.conn_note.configure(
            text="Address and model saved. The token stays in this session.",
            fg=self.app.palette.green,
        )

    def scan_models(self) -> None:
        app = self.app
        if app.busy:
            return
        args = app.current_server()
        app.save()
        self.conn_note.configure(text="Checking for models…", fg=app.palette.muted)
        self.update_badge("Checking")

        def done(result, error):
            if error:
                self.conn_note.configure(text=error, fg=app.palette.red)
                self.update_badge("Unavailable")
                return
            if app.current_server() != args:
                self.conn_note.configure(text="The address or token changed. Refresh again.", fg=app.palette.muted)
                self.update_badge("Not tested")
                return
            self.update_badge("Server reached")
            self.model_box.configure(values=result)
            if result and app.model.get() not in result:
                app.model.set(result[0])
            app.save()
            if result:
                self.conn_note.configure(text=f"Found {len(result)} model(s). Choose a chat or instruct model.", fg=app.palette.green)
            else:
                self.conn_note.configure(
                    text="Server reached, but it returned no models. Install or make one available in the provider, then try again.",
                    fg=app.palette.muted,
                )

        app.run_job(lambda: models(*args), done, label="models")

    def set_busy(self, busy: bool) -> None:
        self.engine_box.state(["disabled"] if busy else ["!disabled"])
        self.scan_button.state(["disabled"] if busy else ["!disabled"])


__all__ = ["ConnectView", "PracticeView", "TutorView", "TutorError"]
