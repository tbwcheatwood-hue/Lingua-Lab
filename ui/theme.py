"""The window palette and ttk theme."""
from __future__ import annotations

from dataclasses import dataclass

from tkinter import ttk


@dataclass(frozen=True)
class Palette:
    bg: str = "#edf2ee"
    card: str = "#ffffff"
    ink: str = "#162e26"
    muted: str = "#466358"
    dark: str = "#183b30"
    accent: str = "#195841"
    pale: str = "#e0efe5"
    border: str = "#d2e0d6"
    green: str = "#215c44"
    red: str = "#972e3c"
    tab: str = "#dce8df"


PALETTE = Palette()


def apply_style(root, family: str, palette: Palette = PALETTE) -> ttk.Style:
    """Configure the clam theme once for the whole window."""
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", font=(family, 11), foreground=palette.ink, background=palette.bg)
    s.configure("TFrame", background=palette.bg)
    s.configure("Card.TFrame", background=palette.card)
    s.configure("TNotebook", background=palette.bg, borderwidth=0)
    s.configure("TNotebook.Tab", background=palette.tab, foreground=palette.ink, padding=(18, 11))
    s.map("TNotebook.Tab", background=[("selected", palette.dark)], foreground=[("selected", "#ffffff")])
    s.configure("TButton", padding=(13, 8), background=palette.pale, foreground=palette.ink, bordercolor=palette.border)
    s.map("TButton", background=[("disabled", palette.bg), ("active", "#c5e1cf")])
    s.configure("Primary.TButton", background=palette.accent, foreground="#ffffff", bordercolor=palette.accent)
    s.map("Primary.TButton", background=[("disabled", "#557165"), ("active", "#24704f")])
    s.configure("TCombobox", padding=5, fieldbackground=palette.card, background=palette.pale, arrowcolor=palette.ink)
    s.map("TCombobox", fieldbackground=[("readonly", palette.card)], foreground=[("readonly", palette.ink)])
    s.configure("TEntry", padding=6, fieldbackground=palette.card)
    s.configure("TSeparator", background=palette.border)
    return s
