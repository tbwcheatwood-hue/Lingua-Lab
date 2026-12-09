"""Hands-free voice drill: prompt, listen, evaluate, advance."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.scheduler import Rating
from core.textnorm import compare_words
from engine.vad import VadMonitor


class HandsFreeDialog(tk.Toplevel):
    """A screen-light loop for one card at a time.

    The app speaks the target, the energy VAD waits for the answer to end,
    Whisper transcribes it, and the phoneme scorer compares it. Feedback is
    spoken and shown; the card is rated Good on a match and Again otherwise.
    The loop runs on worker threads so the window stays responsive.
    """

    def __init__(self, app) -> None:
        super().__init__(app.root)
        self.app = app
        self.monitor: VadMonitor | None = None
        self.automatic = tk.BooleanVar(value=True)
        self.card = app.practice.current_card()
        self.title("Hands-free drill")
        self.transient(app.root)
        self.geometry("640x460")
        self.minsize(520, 380)
        self.configure(bg=app.palette.bg)
        self._build()
        self.bind("<Escape>", lambda _: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.load_card()

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        kit.label(body, "Pimsleur-style voice loop", 17, weight="bold").pack(anchor="w")
        kit.label(
            body,
            "Listen, answer aloud, then stop talking. The app ends the recording after a short silence, "
            "transcribes your answer and gives short spoken feedback.",
            9,
            palette.muted,
            wraplength=560,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))
        self.tag = kit.label(body, "", 9, palette.green, weight="bold")
        self.tag.pack(anchor="w")
        self.prompt = kit.label(body, "", 22, palette.ink, weight="bold", wraplength=540, justify="left", anchor="w")
        self.prompt.pack(fill="x", pady=(4, 8))
        self.status = kit.label(body, "", 11, palette.muted, anchor="w", wraplength=540, justify="left")
        self.status.pack(fill="x")
        self.score = kit.label(body, "", 10, palette.ink, anchor="w", wraplength=540, justify="left")
        self.score.pack(fill="x", pady=(6, 10))

        row = ttk.Frame(body)
        row.pack(fill="x")
        self.start_button = kit.button(row, "Start listening", self.toggle, True)
        self.start_button.pack(side="left")
        kit.button(row, "Repeat prompt (R)", self.say_prompt).pack(side="left", padx=6)
        kit.button(row, "Skip", self.next_card).pack(side="left", padx=6)
        ttk.Checkbutton(row, text="Continue automatically", variable=self.automatic).pack(side="left", padx=(14, 0))
        kit.button(row, "Close", self.close).pack(side="right")

        self.availability = kit.label(body, "", 9, palette.muted, anchor="w", wraplength=560, justify="left")
        self.availability.pack(fill="x", pady=(10, 0))
        availability = self.app.speech.availability()
        notes = []
        if not availability.tts:
            notes.append("No local voice: the prompt is shown, not spoken.")
        if not availability.recorder:
            notes.append("No microphone recorder: hands-free mode cannot run; install arecord or ffmpeg.")
        if not availability.stt:
            notes.append("No recognizer: install faster-whisper or whisper.cpp to check answers.")
        self.availability.configure(text=" ".join(notes) or "Voice, recording and recognition are ready.")

    # -- cards -------------------------------------------------------------
    def load_card(self) -> None:
        self.card = self.app.practice.current_card()
        if self.card is None:
            self.tag.configure(text="NO CARD")
            self.prompt.configure(text="There are no cards in this round.")
            self.start_button.state(["disabled"])
            return
        self.start_button.state(["!disabled"])
        self.tag.configure(text=f"{self.app.active_language} · {self.app.topic.get()}")
        self.prompt.configure(text=self.card.front)
        self.status.configure(text="Press Start listening. The target phrase stays hidden until the feedback.")
        self.score.configure(text="")

    def next_card(self) -> None:
        if self.app.practice.current_card() is None:
            return
        self.stop_monitor()
        self.app.speech.cancel_recording()
        self.app.practice.card_index += 1
        self.app.practice.show_card()
        self.load_card()

    # -- loop --------------------------------------------------------------
    def toggle(self) -> None:
        if self.monitor is not None or self.app.speech.recording():
            self.finish()
            return
        self.begin()

    def say_prompt(self) -> None:
        if self.card is not None:
            self.app.speak(self.card.back, slow=False)

    def begin(self) -> None:
        if self.card is None:
            return
        if not self.app.speech.availability().recorder:
            self.status.configure(text="No microphone recorder is available. Install arecord or ffmpeg.")
            return
        self.score.configure(text="")
        self.status.configure(text="Listen to the prompt…")
        self.say_prompt()
        self.after(1200, self.start_recording)

    def start_recording(self) -> None:
        try:
            path = self.app.speech.start_recording()
        except Exception as exc:  # noqa: BLE001 - SpeechError with a clean message
            self.status.configure(text=str(exc))
            return
        self.start_button.configure(text="Stop and check")
        self.status.configure(text="● Listening — speak your answer, then pause.")
        self.monitor = VadMonitor(path, self._vad_done)
        self.monitor.start()

    def _vad_done(self, ok: bool, message: str, seconds: float) -> None:
        # Called on the VAD thread; move back to the Tk loop.
        self.after(0, lambda: self.finish(ok, message))

    def finish(self, ok: bool | None = None, message: str = "") -> None:
        self.stop_monitor()
        if not self.app.speech.recording():
            self.start_button.configure(text="Start listening")
            return
        if ok is False:
            self.app.speech.cancel_recording()
            self.start_button.configure(text="Start listening")
            self.status.configure(text=message)
            return
        self.start_button.configure(text="Checking…")
        self.app.finish_recording(
            self.card.back if self.card else "",
            on_result=self._heard,
        )

    def _heard(self, result, comparison) -> None:
        self.start_button.configure(text="Start listening")
        if self.card is None:
            return
        score = self.app.last_score
        target = self.card.back
        if score is not None:
            self.score.configure(text=score.message)
        else:
            self.status.configure(text="Heard: " + (result.text or "(nothing)"))
        self.status.configure(
            text=f"Heard: {result.text or '(nothing)'}   ·   Target: {target}"
        )
        correct = comparison["ratio"] >= 0.6
        self.app.session.rate(self.card, Rating.GOOD if correct else Rating.AGAIN)
        self.app.practice.update_progress()
        self.app.progress_view.refresh()
        feedback = "Correct." if correct else f"Try again. The phrase is: {target}."
        self.app.speak(feedback if correct else target, slow=False)
        if self.automatic.get():
            self.after(1800, self.next_card)
        else:
            self.start_button.configure(text="Next card", command=self.next_card)

    def stop_monitor(self) -> None:
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None
        if self.start_button.cget("text") == "Stop and check":
            self.start_button.configure(text="Start listening")

    def close(self) -> None:
        self.stop_monitor()
        self.app.cancel_speech()
        self.destroy()


__all__ = ["HandsFreeDialog"]
