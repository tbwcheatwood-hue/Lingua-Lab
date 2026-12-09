"""Small widget factory shared by the views."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ui.theme import PALETTE, Palette


class Widgetkit:
    """Creates widgets with the app's font and palette."""

    def __init__(self, family: str, palette: Palette = PALETTE) -> None:
        self.family = family
        self.palette = palette

    def label(self, parent, text: str = "", size: int = 11, fg=None, bg=None, weight: str = "normal", **kwargs):
        return tk.Label(
            parent,
            text=text,
            font=(self.family, size, weight),
            bg=bg or self.palette.bg,
            fg=fg or self.palette.ink,
            **kwargs,
        )

    def button(self, parent, text: str, command, primary: bool = False) -> ttk.Button:
        return ttk.Button(
            parent,
            text=text,
            command=command,
            style="Primary.TButton" if primary else "TButton",
        )

    def combo(self, parent, variable, options, width: int = 25, callback=None, edit: bool = False):
        box = ttk.Combobox(
            parent,
            textvariable=variable,
            values=options,
            width=width,
            state="normal" if edit else "readonly",
        )
        if callback:
            box.bind("<<ComboboxSelected>>", lambda _: callback())
        return box

    def reading_pane(self, parent, height: int = 9, size: int = 12) -> tk.Text:
        """A read-only, selectable text pane."""
        return tk.Text(
            parent,
            wrap="word",
            height=height,
            font=(self.family, size),
            bg=self.palette.card,
            fg=self.palette.ink,
            padx=16,
            pady=13,
            relief="flat",
            highlightbackground=self.palette.border,
            highlightthickness=1,
            state="disabled",
            selectbackground="#bde2cc",
        )
