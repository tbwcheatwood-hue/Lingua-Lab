"""The tutor, practice and connection views."""
from __future__ import annotations

import random
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.decks import NOTES
from core.dictionary import DictionaryIndex
from core.frequency import FrequencyIndex
from core.scheduler import Rating
from core.textnorm import (
    accepted_answers,
    check_answer,
    cloze_prompt,
    compare_words,
    comparison_text,
    confusable_answers,
)
from engine import tutor
from engine.prompts import MODES, SCENARIOS
from ui.audio_view import WaveformDialog
from ui.voice import HandsFreeDialog
from engine.providers import ENGINES, TutorError, models, test_connection
from engine.speech import STT_CHOICES, STT_VALUES, TTS_CHOICES, TTS_VALUES, SpeechConfig, SpeechError

HINT = {
    "Conversation": "Say hello in your target language, or click Start with AI for an opening question.",
    "Role-play": "Scenario: {scenario}. Start with AI or write your first line to begin.",
    "Correct my writing": "Paste or type a sentence or short paragraph. The tutor will suggest a natural rewrite and explain what changed.",
}
DRILLS = ("Flashcards", "Cloze", "Dictation")
SHORTCUT_HINT = "Space reveal  ·  1–4 rate  ·  R replay  ·  S slow  ·  M speak  ·  L look up  ·  Esc stop or cancel"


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
        palette = self.app.palette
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
        self.transcript.tag_configure("head", foreground=palette.green, font=(kit.family, 9, "bold"), spacing1=6)
        self.transcript.tag_configure("body", spacing3=9)
        self.transcript.bind("<Double-Button-1>", lambda _: self.app.lookup())

        self.status = kit.label(p, "Ready", fg=palette.muted, anchor="w", justify="left", wraplength=680)
        self.status.pack(fill="x", pady=(8, 5))

        composer = ttk.Frame(p)
        composer.pack(fill="x")
        self.draft = tk.Text(
            composer,
            height=3,
            wrap="word",
            font=(kit.family, 12),
            bg=palette.card,
            fg=palette.ink,
            padx=8,
            pady=6,
            highlightbackground=palette.border,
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

        speech = ttk.Frame(p)
        speech.pack(fill="x", pady=(7, 0))
        self.replay_button = kit.button(speech, "Replay reply (R)", lambda: self.app.replay_last())
        self.replay_button.pack(side="left")
        self.slow_button = kit.button(speech, "Slow (S)", lambda: self.app.replay_last(slow=True))
        self.slow_button.pack(side="left", padx=(6, 0))
        self.speak_button = kit.button(speech, "Shadow reply (M)", lambda: self.app.shadow_last())
        self.speak_button.pack(side="left", padx=(6, 0))
        self.lookup_button = kit.button(speech, "Look up word (L)", lambda: self.app.lookup())
        self.lookup_button.pack(side="left", padx=(6, 0))
        self.stop_button = kit.button(speech, "Stop (Esc)", self.app.escape)
        self.stop_button.pack(side="left", padx=(6, 0))
        self.corrections = ttk.Checkbutton(
            speech,
            text="Coaching notes",
            variable=self.app.show_corrections,
            command=self.app.save,
        )
        self.corrections.pack(side="left", padx=(10, 0))
        self.speech_note = kit.label(speech, "", 9, palette.muted, anchor="w", justify="left", wraplength=220)
        self.speech_note.pack(side="left", padx=(10, 0))
        kit.label(
            p,
            "Select words in a reply and press L to look them up. Ctrl / ⌘ + Enter sends.",
            9,
            palette.muted,
        ).pack(anchor="w", pady=(6, 0))
        kit.label(p, SHORTCUT_HINT, 8, palette.muted).pack(anchor="w", pady=(2, 0))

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
                hint + "\n\nSet up LM Studio, Ollama or an OpenAI-compatible server in Connection first. "
                "Offline practice doesn’t need a model.\n",
                "body",
            )
        for role, value in history:
            w.insert("end", ("YOU" if role == "user" else "TUTOR") + "\n", "head")
            w.insert("end", value + "\n", "body")
        w.configure(state="disabled")
        w.see("end")

    def selected_text(self) -> str:
        try:
            return self.transcript.get("sel.first", "sel.last").strip()
        except tk.TclError:
            return ""

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, fg=self.app.palette.red if error else self.app.palette.muted)

    def set_busy(self, busy: bool) -> None:
        state = ["disabled"] if busy else ["!disabled"]
        for widget in (self.send_button, self.start_button, self.clear_button):
            widget.state(state)

    def update_speech_note(self, text: str, error: bool = False) -> None:
        self.speech_note.configure(text=text, fg=self.app.palette.red if error else self.app.palette.muted)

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
        mode = app.mode.get()
        prior = app.messages.get(key, [])
        updated = [*prior, ("user", value)]
        engine, base, token, model = (*app.current_server(), app.model.get())
        language, level, scenario = key[0], key[1], key[3]
        app.messages[key] = updated
        self.render()
        if starter is None:
            self.draft.delete("1.0", "end")
        self.set_status(f"Waiting for {engine}… First replies can take a little longer.")

        def work():
            if mode == "Role-play":
                return tutor.ask("roleplay", engine, base, token, model, language, level, scenario, updated)
            if mode == "Correct my writing":
                return tutor.ask("correction", engine, base, token, model, language, level, scenario, updated)
            return tutor.plain_reply(engine, base, token, model, language, level, mode, scenario, updated)

        def done(reply, error):
            if error:
                app.messages[key] = prior
                if app.key() == key:
                    self.render()
                    if starter is None and not self.draft.get("1.0", "end-1c").strip():
                        self.draft.insert("1.0", value)
                self.set_status(error, error=True)
                return
            if reply.kind == "roleplay" and reply.data is not None and not app.show_corrections.get():
                reply.data = {**reply.data, "coaching_note": ""}
            text = reply.display()
            app.messages[key] = [*updated, ("assistant", text)][-40:]
            if app.key() == key:
                app.last_reply = (key, app.spoken_part(reply))
                self.render()
            app.session.bump_ai_replies(key[0])
            app.practice.update_progress()
            self.set_status("Ready")

        app.run_job(work, done, label="chat")


class PracticeView:
    """Offline flashcards, quizzes, cloze and dictation with four review answers."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.pile: list = []
        self.card_index = 0
        self.due_count = 0
        self.quiz: list = []
        self.q_index = 0
        self.q_score = 0
        self.drill_state: dict | None = None
        self.entry_var = tk.StringVar()
        self.banner = None
        self._build()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        self.banner = ttk.Frame(p, style="Card.TFrame", padding=(14, 10))

        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 8))
        self.topic_box = kit.combo(row, self.app.topic, (), 16, self.reset)
        self.topic_box.pack(side="left")
        self.drill_box = kit.combo(row, self.app.drill, DRILLS, 12, self.reset)
        self.drill_box.pack(side="left", padx=(7, 0))
        self.cards_button = kit.button(row, "Start round", self.reset)
        self.cards_button.pack(side="left", padx=7)
        self.quiz_button = kit.button(row, "Quick quiz", self.start_quiz, True)
        self.quiz_button.pack(side="left")
        self.record_indicator = kit.label(row, "", 10, palette.red, weight="bold")
        self.record_indicator.pack(side="right")
        self.progress_label = kit.label(p, "", 10, palette.muted, anchor="w")
        self.progress_label.pack(fill="x", pady=(3, 12))

        self.study_card = ttk.Frame(p, padding=(22, 17), style="Card.TFrame")
        self.study_card.pack(fill="both", expand=True)
        self.card_tag = kit.label(self.study_card, "", 10, palette.green, palette.card, "bold", anchor="w")
        self.card_tag.pack(fill="x")
        self.front = kit.label(self.study_card, "", 25, palette.ink, palette.card, "bold", wraplength=650, justify="left", anchor="w")
        self.front.pack(fill="x", pady=(6, 4))
        self.frequency = kit.label(self.study_card, "", 9, palette.muted, palette.card, anchor="w")
        self.frequency.pack(fill="x")
        self.back = kit.label(self.study_card, "", 15, palette.green, palette.card, wraplength=650, justify="left", anchor="w")
        self.back.pack(fill="x")
        self.example = tk.Text(
            self.study_card,
            height=2,
            wrap="word",
            font=(kit.family, 14),
            bg=palette.card,
            fg=palette.ink,
            relief="flat",
            highlightthickness=0,
            padx=0,
            pady=2,
            state="disabled",
            takefocus=1,
            selectbackground="#bde2cc",
            cursor="arrow",
        )
        self.example.pack(fill="x")
        self.example.bind("<Double-Button-1>", lambda _: self.app.lookup())
        self.actions = ttk.Frame(self.study_card, style="Card.TFrame")
        self.actions.pack(fill="x", pady=(10, 0))
        self.note = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=680, justify="left")
        self.note.pack(fill="x", pady=(8, 0))
        kit.label(p, SHORTCUT_HINT, 8, palette.muted).pack(anchor="w", pady=(2, 0))

    # -- first run ---------------------------------------------------------
    def show_first_run(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        for widget in self.banner.winfo_children():
            widget.destroy()
        kit.label(
            self.banner,
            "Start here: Spanish works offline. Reveal the card, then choose Again, Hard, Good or Easy.",
            10,
            palette.ink,
            palette.card,
            "bold",
            wraplength=520,
            justify="left",
        ).pack(side="left")
        kit.button(self.banner, "Set up local AI", self.app.open_ai_setup).pack(side="right")
        kit.button(self.banner, "Dismiss", self.dismiss_first_run).pack(side="right", padx=6)
        self.banner.pack(fill="x", pady=(0, 10), before=self.study_card)

    def dismiss_first_run(self) -> None:
        self.banner.pack_forget()
        self.app.mark_onboarded()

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

    def reset(self) -> None:
        app = self.app
        if not hasattr(app, "session"):
            return
        language = app.active_language
        topic = app.topic.get()
        self.pile = app.session.queue(language, topic)
        self.due_count = app.session.due_count(self.pile)
        self.card_index = 0
        self.drill_state = None
        self.update_progress()
        self.note.configure(
            text=app.catalog.note(language)
            if app.catalog.deck(language)
            else NOTES.get(language, "Practice at your own pace. Cards you miss return sooner.")
        )
        self.show_card()
        self.app.save()

    def clear_actions(self) -> None:
        for widget in self.actions.winfo_children():
            widget.destroy()

    def current_card(self):
        if 0 <= self.card_index < len(self.pile):
            return self.pile[self.card_index]
        return None

    def set_example(self, text: str = "") -> None:
        self.example.configure(state="normal")
        self.example.delete("1.0", "end")
        if text:
            self.example.insert("1.0", text)
        self.example.configure(state="disabled")

    def example_selection(self) -> str:
        try:
            return self.example.get("sel.first", "sel.last").strip()
        except tk.TclError:
            return ""

    def show_card(self) -> None:
        self.clear_actions()
        self.back.configure(text="")
        self.frequency.configure(text="")
        self.set_example("")
        self.card_tag.configure(fg=self.app.palette.green)
        drill = self.app.drill.get()
        if drill == "Cloze":
            self.show_cloze()
        elif drill == "Dictation":
            self.show_dictation()
        else:
            self.show_flashcard()

    def _empty_or_done(self) -> None:
        if not self.pile:
            self.card_tag.configure(text="AI TUTOR AVAILABLE")
            self.front.configure(text="No cards for this topic")
            self.back.configure(text="Use the AI Tutor tab, or import cards in Connection.")
            return
        self.card_tag.configure(text="ROUND COMPLETE")
        self.front.configure(text="You finished this round.")
        self.back.configure(text="Reviews are saved on this computer. Due cards return to the queue.")
        self.app.kit.button(self.actions, "Review again", self.reset).pack(anchor="w")

    # -- flashcards --------------------------------------------------------
    def show_flashcard(self) -> None:
        card = self.current_card()
        if card is None:
            self._empty_or_done()
            return
        self.card_tag.configure(
            text=f"FLASHCARD  {self.card_index + 1} / {len(self.pile)}   ·   {self.due_count} DUE AT START"
        )
        self.front.configure(text=card.front)
        self.app.kit.button(self.actions, "Reveal translation", self.reveal, True).pack(anchor="w")

    def reveal(self) -> None:
        card = self.current_card()
        if card is None or self.app.drill.get() != "Flashcards":
            return
        self.back.configure(text=card.back)
        self.frequency.configure(text=self.app.word_badge(card.back))
        self.set_example(card.back)
        self.clear_actions()
        for rating in (Rating.AGAIN, Rating.HARD, Rating.GOOD, Rating.EASY):
            self.app.kit.button(
                self.actions,
                f"{int(rating)}  {rating.name.title()}",
                lambda r=rating: self.rate(r),
                rating == Rating.GOOD,
            ).pack(side="left", padx=(0, 6))
        audio = ttk.Frame(self.study_card, style="Card.TFrame")
        audio.pack(fill="x", pady=(8, 0))
        self.app.kit.button(audio, "Hear it (R)", lambda: self.say(card, slow=False)).pack(side="left")
        self.app.kit.button(audio, "Slow (S)", lambda: self.say(card, slow=True)).pack(side="left", padx=6)
        self.app.kit.button(audio, "Speak it (M)", lambda: self.shadow(card)).pack(side="left")
        self.app.kit.button(audio, "Hands-free", lambda: HandsFreeDialog(self.app)).pack(side="left", padx=6)
        self.app.kit.button(audio, "Look up (L)", lambda: self.app.lookup(card.back)).pack(side="left", padx=(6, 0))

    def say(self, card, slow: bool) -> None:
        self.app.speak(card.back, slow=slow)

    def shadow(self, card) -> None:
        self.app.record_and_compare(card.back, on_result=lambda stt, comparison: self.show_comparison(card, stt, comparison))

    def show_comparison(self, card, stt, comparison) -> None:
        message = f"{comparison_text(comparison)}. Standard spelling: {card.back}"
        if getattr(self.app, "last_score", None) is not None:
            message += f"\n{self.app.last_score.message}"
        self.note.configure(text=message)
        if getattr(self.app, "last_wave", None):
            self.clear_actions()
            self.app.kit.button(
                self.actions, "Waveform and pitch", lambda: WaveformDialog(self.app, card.back, self.app.last_wave)
            ).pack(anchor="w")

    def rate(self, rating: Rating) -> None:
        card = self.current_card()
        if card is None:
            return
        self.app.session.rate(card, rating)
        self.update_progress()
        self.app.mark_onboarded()
        self.app.progress_view.refresh()
        self.card_index += 1
        self.show_card()

    # -- cloze and dictation ----------------------------------------------
    def show_cloze(self) -> None:
        card = self.current_card()
        if card is None:
            self._empty_or_done()
            return
        prompt, answer = cloze_prompt(card)
        expected = accepted_answers(card.back, card.accept) if answer == card.back else [answer]
        self.drill_state = {"card": card, "answer": answer, "expected": expected, "checked": False}
        self.card_tag.configure(text=f"CLOZE  {self.card_index + 1} / {len(self.pile)}")
        self.front.configure(text=prompt)
        self.back.configure(text="Type the missing part. Enter checks.")
        entry = ttk.Entry(self.actions, textvariable=self.entry_var, width=34)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _: self.check_drill())
        entry.focus_set()
        self.app.kit.button(self.actions, "Check", self.check_drill, True).pack(side="left", padx=6)

    def show_dictation(self) -> None:
        card = self.current_card()
        if card is None:
            self._empty_or_done()
            return
        self.drill_state = {
            "card": card,
            "answer": card.back,
            "expected": accepted_answers(card.back, card.accept),
            "checked": False,
        }
        self.card_tag.configure(text=f"DICTATION  {self.card_index + 1} / {len(self.pile)}")
        self.front.configure(text="Listen, then type or say the phrase")
        self.back.configure(text="Press R to hear it, S for slow, M to speak your answer.")
        availability = self.app.speech.availability()
        if not availability.tts:
            self.note.configure(text=f"No local voice is available, so there is nothing to listen to. {availability.tts_detail}")
        audio = ttk.Frame(self.study_card, style="Card.TFrame")
        audio.pack(fill="x", pady=(8, 0))
        self.app.kit.button(audio, "Hear it (R)", lambda: self.say(card, slow=False)).pack(side="left")
        self.app.kit.button(audio, "Slow (S)", lambda: self.say(card, slow=True)).pack(side="left", padx=6)
        self.app.kit.button(audio, "Speak it (M)", lambda: self.speech_answer(card)).pack(side="left")
        self.app.kit.button(audio, "Hands-free", lambda: HandsFreeDialog(self.app)).pack(side="left", padx=6)
        entry = ttk.Entry(self.actions, textvariable=self.entry_var, width=34)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _: self.check_drill())
        entry.focus_set()
        self.app.kit.button(self.actions, "Check", self.check_drill, True).pack(side="left", padx=6)

    def _confusable(self, language: str) -> set[str]:
        answers = [
            card.back
            for topic in self.app.session.topics(language)
            for card in self.app.session.cards(language, topic)
        ]
        return confusable_answers(answers)

    def check_drill(self, spoken_text: str | None = None) -> None:
        state = self.drill_state
        if not state or state["checked"]:
            return
        card = state["card"]
        value = spoken_text if spoken_text is not None else self.entry_var.get()
        result = check_answer(
            value,
            state["expected"],
            confusable=self._confusable(card.language),
        )
        state["checked"] = True
        self.app.session.rate(card, Rating.GOOD if result["ok"] else Rating.AGAIN)
        self.update_progress()
        self.app.mark_onboarded()
        self.app.progress_view.refresh()
        if result["ok"]:
            message = "Correct."
            if result["accent_only"]:
                message += f"  Accepted without accents; standard spelling: {card.back}"
        else:
            message = f"Not quite. Standard spelling: {card.back}"
        if spoken_text is not None:
            comparison = compare_words(card.back, spoken_text)
            self.note.configure(text=comparison_text(comparison))
        self.back.configure(text=f"{message}\nYour answer: {value or '(nothing)'}")
        self.frequency.configure(text=self.app.word_badge(card.back))
        self.clear_actions()
        self.app.kit.button(self.actions, "Next card", self.next_drill, True).pack(anchor="w")
        self.entry_var.set("")

    def next_drill(self) -> None:
        self.card_index += 1
        self.drill_state = None
        self.show_card()

    def set_pile(self, cards) -> None:
        """Replace the round with an explicit list, e.g. the weakest cards."""
        self.pile = list(cards)
        self.due_count = self.app.session.due_count(self.pile)
        self.card_index = 0
        self.drill_state = None
        self.show_card()

    def speech_answer(self, card) -> None:
        self.app.record_and_compare(card.back, on_result=lambda stt, comparison: self.check_drill(spoken_text=stt.text))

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

    # -- speech state ------------------------------------------------------
    def set_recording(self, recording: bool) -> None:
        self.record_indicator.configure(text="● RECORDING — press M or Esc to stop" if recording else "")

    def stop_timers(self) -> None:
        self.app.speech.stop()
        self.app.speech.cancel_recording()
        self.set_recording(False)

    def set_busy(self, busy: bool) -> None:
        """Practice does not use the network, so nothing is disabled."""


class ConnectView:
    """Provider, speech and data setup."""

    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self._build()
        self.refresh_speech()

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
        self.test_button = kit.button(row, "Test connection", self.test_model)
        self.test_button.pack(side="left", padx=8)
        kit.button(row, "Save settings", self.save_connection).pack(side="left")
        self.conn_note = kit.label(p, "", 11, palette.muted, anchor="w", wraplength=680, justify="left")
        self.conn_note.pack(fill="x", pady=(0, 8))
        kit.label(
            p,
            "LM Studio: open Developer → Start server.\n"
            "Ollama: start the app or run ollama serve; install a chat model first.\n"
            "OpenAI-compatible: any local server with /v1/models and /v1/chat/completions, for example llama.cpp.\n"
            "Addresses must be loopback or a private LAN address. Tokens stay in memory only.",
            10,
            palette.muted,
            anchor="w",
            justify="left",
            wraplength=680,
        ).pack(fill="x")

        ttk.Separator(p).pack(fill="x", pady=(14, 10))
        kit.label(p, "Speech (optional, local only)", 15, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Speech uses the local engines and model files you installed. Automatic model downloads are disabled.",
            10,
            palette.muted,
            wraplength=680,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))
        speech = ttk.Frame(p)
        speech.pack(fill="x")
        speech.columnconfigure(1, weight=1)
        self.tts_box = kit.combo(speech, self.app.tts_choice, TTS_CHOICES, 18, self.save_speech)
        self.stt_box = kit.combo(speech, self.app.stt_choice, STT_CHOICES, 18, self.save_speech)
        self.piper_entry = ttk.Entry(speech, textvariable=self.app.piper_model)
        self.kokoro_entry = ttk.Entry(speech, textvariable=self.app.kokoro_voice)
        self.stt_entry = ttk.Entry(speech, textvariable=self.app.stt_model)
        self.input_entry = ttk.Entry(speech, textvariable=self.app.input_device)
        for index, (label, widget) in enumerate(
            (
                ("TEXT TO SPEECH", self.tts_box),
                ("PIPER MODEL (.onnx)", self.piper_entry),
                ("KOKORO VOICE", self.kokoro_entry),
                ("SPEECH TO TEXT", self.stt_box),
                ("WHISPER MODEL", self.stt_entry),
                ("INPUT DEVICE (optional)", self.input_entry),
            )
        ):
            kit.label(speech, label, 9, palette.muted, weight="bold").grid(row=index, column=0, sticky="w", padx=(0, 12), pady=3)
            widget.grid(row=index, column=1, sticky="ew", pady=3)
        picker = ttk.Frame(p)
        picker.pack(fill="x", pady=(6, 0))
        kit.button(picker, "Choose Piper model…", self.pick_piper).pack(side="left")
        kit.button(picker, "Choose whisper model…", self.pick_stt).pack(side="left", padx=6)
        self.speech_status = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=680, justify="left")
        self.speech_status.pack(fill="x", pady=(8, 0))
        cache = ttk.Frame(p)
        cache.pack(fill="x", pady=(6, 0))
        kit.button(cache, "Clear audio cache", self.clear_cache).pack(side="left")
        self.cache_label = kit.label(cache, "", 10, palette.muted)
        self.cache_label.pack(side="left", padx=10)

        ttk.Separator(p).pack(fill="x", pady=(14, 10))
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

        ttk.Separator(p).pack(fill="x", pady=(14, 10))
        kit.label(p, "Offline dictionary and frequency", 15, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Packs load from your user data folder. Nothing is downloaded. JSON, StarDict and SQLite packs "
            "work without a model; a frequency list adds Top 1k / 5k / 10k / Rare badges.",
            10,
            palette.muted,
            wraplength=680,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 6))
        packs_row = ttk.Frame(p)
        packs_row.pack(fill="x")
        kit.button(packs_row, "Reload packs", self.reload_packs).pack(side="left")
        kit.button(packs_row, "Choose dictionary folder…", self.pick_dictionary_folder).pack(side="left", padx=6)
        kit.button(packs_row, "Choose frequency folder…", self.pick_frequency_folder).pack(side="left")
        self.packs_note = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=680, justify="left")
        self.packs_note.pack(fill="x", pady=(8, 0))

        ttk.Separator(p).pack(fill="x", pady=(14, 10))
        kit.label(p, "Companion server (optional, for a phone)", 15, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Serve a dark review page on your local network. The server needs the companion extra "
            "(fastapi, uvicorn), a PIN of at least 6 characters, and this database. Keep it on loopback "
            "unless you trust every device on the network.",
            10,
            palette.muted,
            wraplength=680,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 6))
        companion = ttk.Frame(p)
        companion.pack(fill="x")
        self.companion_host = tk.StringVar(value=self.app.store.get_setting("companion_host", "127.0.0.1"))
        self.companion_port = tk.StringVar(value=str(self.app.store.get_setting("companion_port", 8765)))
        self.companion_pin = tk.StringVar()
        kit.label(companion, "HOST", 9, palette.muted, weight="bold").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Entry(companion, textvariable=self.companion_host, width=18).grid(row=0, column=1, padx=(0, 10))
        kit.label(companion, "PORT", 9, palette.muted, weight="bold").grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Entry(companion, textvariable=self.companion_port, width=7).grid(row=0, column=3, padx=(0, 10))
        kit.label(companion, "PIN", 9, palette.muted, weight="bold").grid(row=0, column=4, sticky="w", padx=(0, 6))
        ttk.Entry(companion, textvariable=self.companion_pin, width=10, show="*").grid(row=0, column=5, padx=(0, 6))
        kit.button(companion, "Generate", self.make_pin).grid(row=0, column=6, padx=(0, 6))
        self.start_server_button = kit.button(companion, "Start server", self.start_companion, True)
        self.start_server_button.grid(row=0, column=7, padx=(0, 6))
        kit.button(companion, "Stop", self.stop_companion).grid(row=0, column=8)
        self.companion_note = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=680, justify="left")
        self.companion_note.pack(fill="x", pady=(8, 0))

    # -- provider ----------------------------------------------------------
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

    def test_model(self) -> None:
        app = self.app
        if app.busy:
            return
        app.save()
        args = (*app.current_server(), app.model.get().strip())
        self.conn_note.configure(text="Testing the server and the selected model…", fg=app.palette.muted)
        self.update_badge("Testing")

        def done(check, error):
            if error:
                self.conn_note.configure(text=error, fg=app.palette.red)
                self.update_badge("Unavailable")
                return
            if check.reachable and check.answered:
                badge, colour = "Model answered", app.palette.green
            elif check.reachable:
                badge, colour = "Server reached", app.palette.muted
            else:
                badge, colour = "Unavailable", app.palette.red
            self.update_badge(badge)
            self.conn_note.configure(text=check.message, fg=colour)
            if check.models and not self.model_box.cget("values"):
                self.model_box.configure(values=list(check.models))

        app.run_job(lambda: test_connection(*args), done, label="test")

    # -- speech ------------------------------------------------------------
    def save_speech(self) -> None:
        self.app.save_speech()
        self.refresh_speech()

    def refresh_speech(self) -> None:
        availability = self.app.speech.availability()
        lines = [
            availability.tts_detail if not availability.tts else f"Voice: {availability.tts_engine} is ready.",
            availability.playback_detail,
            availability.stt_detail if not availability.stt else f"Recognizer: {availability.stt_engine} is ready.",
            availability.recorder_detail,
        ]
        self.speech_status.configure(text="\n".join(line for line in lines if line))
        self.cache_label.configure(text=f"Audio cache: {availability.cache_mb:.1f} MB")
        self.app.tutor.update_speech_note("" if availability.tts else "Speech is unavailable; see Connection.")

    def clear_cache(self) -> None:
        removed, freed = self.app.speech.clear_cache()
        self.cache_label.configure(text=f"Audio cache: {self.app.speech.cache_size_mb():.1f} MB")
        self.conn_note.configure(
            text=f"Removed {removed} cached audio file(s), {freed / (1024 * 1024):.1f} MB.",
            fg=self.app.palette.muted,
        )

    def pick_piper(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root, title="Choose a Piper voice model", filetypes=[("ONNX model", "*.onnx")]
        )
        if path:
            self.app.piper_model.set(path)
            self.save_speech()

    def pick_stt(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root,
            title="Choose a whisper model",
            filetypes=[("Whisper model", "*.bin *.gguf *.pt"), ("All files", "*")],
        )
        if path:
            self.app.stt_model.set(path)
            self.save_speech()

    # -- offline packs -----------------------------------------------------
    def update_packs(self) -> None:
        app = self.app
        note = f"{app.dictionary.describe()}\n{app.frequency.describe()}"
        if app.dictionary.errors or app.frequency.errors:
            note += "\n" + " ".join((app.dictionary.errors + app.frequency.errors)[:3])
        note += f"\nDictionary folder: {app.dictionary.directory}\nFrequency folder: {app.frequency.directory}"
        self.packs_note.configure(text=note)

    def reload_packs(self) -> None:
        app = self.app
        app.dictionary.close()
        app.dictionary = DictionaryIndex(app.dictionary.directory)
        app.frequency = FrequencyIndex(app.frequency.directory)
        app.dictionary.load()
        app.frequency.load()
        self.update_packs()
        app.save()

    def pick_dictionary_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self.app.root, title="Choose the dictionary pack folder")
        if not folder:
            return
        self.app.dictionary.close()
        self.app.dictionary = DictionaryIndex(folder)
        self.app.dictionary.load()
        self.update_packs()
        self.app.save()

    def pick_frequency_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self.app.root, title="Choose the frequency list folder")
        if not folder:
            return
        self.app.frequency = FrequencyIndex(folder)
        self.app.frequency.load()
        self.update_packs()
        self.app.save()

    # -- companion server --------------------------------------------------
    def make_pin(self) -> None:
        import secrets

        self.companion_pin.set(str(secrets.randbelow(900_000) + 100_000))
        self.companion_note.configure(text="PIN generated. Type it on the phone.", fg=self.app.palette.green)

    def start_companion(self) -> None:
        app = self.app
        if getattr(app, "companion", None) is not None and app.companion.running:
            self.companion_note.configure(text="The server is already running.", fg=app.palette.muted)
            return
        pin = self.companion_pin.get().strip()
        if len(pin) < 6:
            self.companion_note.configure(text="Set a PIN of at least 6 characters first.", fg=app.palette.red)
            return
        host = self.companion_host.get().strip() or "127.0.0.1"
        try:
            port = int(self.companion_port.get().strip() or "8765")
        except ValueError:
            self.companion_note.configure(text="The port must be a number.", fg=app.palette.red)
            return
        if not 1 <= port <= 65535:
            self.companion_note.configure(text="The port must be between 1 and 65535.", fg=app.palette.red)
            return
        try:
            from server.api import CompanionAPI
            from server.app import CompanionServer
        except Exception as exc:  # noqa: BLE001 - optional dependency
            self.companion_note.configure(text=f"The companion server is unavailable: {exc}", fg=app.palette.red)
            return
        try:
            api = CompanionAPI(app.store, app.catalog, app.scheduler, pin, app.clock, language=app.active_language)
            server = CompanionServer(api, host, port)
            url = server.start()
        except Exception as exc:  # noqa: BLE001 - a port in use is a message, not a crash
            self.companion_note.configure(text=f"The server could not start: {exc}", fg=app.palette.red)
            return
        app.companion = server
        app.store.set_setting("companion_host", host)
        app.store.set_setting("companion_port", port)
        warning = ""
        if host not in ("127.0.0.1", "localhost", "::1"):
            warning = "  This address is reachable from other devices; use it only on a trusted network."
        self.companion_note.configure(
            text=f"Serving {url} — open that address on the phone and enter the PIN.{warning}",
            fg=app.palette.green,
        )

    def stop_companion(self) -> None:
        server = getattr(self.app, "companion", None)
        if server is not None:
            server.stop()
            self.app.companion = None
        self.companion_note.configure(text="Companion server stopped.", fg=self.app.palette.muted)

    def set_busy(self, busy: bool) -> None:
        self.engine_box.state(["disabled"] if busy else ["!disabled"])
        self.scan_button.state(["disabled"] if busy else ["!disabled"])
        self.test_button.state(["disabled"] if busy else ["!disabled"])


__all__ = ["ConnectView", "DRILLS", "PracticeView", "SHORTCUT_HINT", "TutorView", "SpeechConfig", "SpeechError", "TutorError"]
