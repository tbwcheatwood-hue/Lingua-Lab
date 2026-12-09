"""Waveform and pitch overlay for a shadowing attempt."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from engine.vad import wave_shapes


class WaveformDialog(tk.Toplevel):
    """Draw the user's recording against synthesized reference audio.

    The drawing shows amplitude and a rough zero-crossing pitch contour. It is
    a visual aid, not a pronunciation grade, and the raw recording is deleted
    before this window opens.
    """

    def __init__(self, app, target: str, user_shapes: dict | None = None) -> None:
        super().__init__(app.root)
        self.app = app
        self.target = target
        self.user_shapes = user_shapes or {}
        self.reference_shapes: dict = {}
        self.title("Waveform and pitch comparison")
        self.transient(app.root)
        self.geometry("700x500")
        self.minsize(560, 420)
        self.configure(bg=app.palette.bg)
        self._build()
        self.draw()

    def _build(self) -> None:
        kit = self.app.kit
        palette = self.app.palette
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        kit.label(body, "Shadowing comparison", 17, weight="bold").pack(anchor="w")
        kit.label(body, self.target, 13, palette.green).pack(anchor="w", pady=(2, 2))
        kit.label(
            body,
            "Top row: your recording. Bottom row: the synthesized reference. The line is a rough "
            "pitch estimate from zero crossings. It is not a pronunciation score.",
            9,
            palette.muted,
            wraplength=620,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        self.canvas = tk.Canvas(body, height=270, bg=palette.card, highlightthickness=1, highlightbackground=palette.border)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.reference_button = kit.button(row, "Synthesize reference", self.make_reference)
        self.reference_button.pack(side="left")
        self.note = kit.label(row, "", 9, palette.muted, anchor="w", wraplength=430, justify="left")
        self.note.pack(side="left", padx=10)
        kit.button(row, "Close", self.destroy).pack(side="right")

    def draw(self) -> None:
        palette = self.app.palette
        self.canvas.delete("all")
        width = max(self.canvas.winfo_width(), 480)
        height = max(self.canvas.winfo_height(), 240)
        half = height // 2
        self.canvas.create_line(8, half, width - 8, half, fill=palette.border)
        for index, (label, shapes, top) in enumerate(
            (("YOUR RECORDING", self.user_shapes, 0), ("REFERENCE", self.reference_shapes, 1))
        ):
            base = 16 + top * (half - 8)
            area = half - 32
            self.canvas.create_text(12, base, anchor="nw", text=label, fill=palette.muted, font=(self.app.family, 8, "bold"))
            wave = shapes.get("wave") or []
            if not wave:
                self.canvas.create_text(
                    width / 2, base + area / 2, text=(
                        "No recording yet." if index == 0 else "No reference audio. Use Synthesize reference."
                    ), fill=palette.muted, font=(self.app.family, 10),
                )
                continue
            slot = (width - 28) / max(len(wave), 1)
            mid = base + area * 0.45
            for position, amplitude in enumerate(wave):
                x = 14 + position * slot
                self.canvas.create_line(x, mid - amplitude * area * 0.42, x, mid + amplitude * area * 0.42, fill=palette.green)
            pitch = shapes.get("pitch") or []
            if len(pitch) > 1:
                points = []
                for position, value in enumerate(pitch):
                    points.extend((14 + position * (width - 28) / (len(pitch) - 1), base + area * 0.92 - value * area * 0.4))
                self.canvas.create_line(*points, fill=palette.red, width=1)

    def make_reference(self) -> None:
        if self.app.speech_jobs.busy:
            return
        target = self.target
        locale = self.app.locale()
        self.note.configure(text="Synthesizing the reference…")
        self.reference_button.state(["disabled"])

        def work():
            result = self.app.speech.synthesize(target, locale, 1.0)
            shapes = {}
            if result.ok and result.path:
                shapes = wave_shapes(result.path)
            return result, shapes

        def done(payload, error):
            if not self.winfo_exists():
                return
            self.reference_button.state(["!disabled"])
            if error:
                self.note.configure(text=error)
                return
            result, shapes = payload
            if not result.ok:
                self.note.configure(text=result.message)
                return
            self.reference_shapes = shapes
            self.note.configure(text=f"Reference from {result.engine}. Raw recordings are not kept.")
            self.draw()

        self.app.run_speech_job(work, done)


__all__ = ["WaveformDialog"]
