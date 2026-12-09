"""Focus-aware keyboard shortcuts.

The window binds keys at the toplevel. Plain characters are only handled when
the focused widget is not a text field, so typing never triggers a shortcut.
Escape is always handled, so it can cancel or leave a mode from anywhere.
"""
from __future__ import annotations

from typing import Callable

TYPING_CLASSES = {"Text", "Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox"}
BUTTON_CLASSES = {"Button", "TButton"}


def focused_class(root) -> str:
    """The class name of the focused widget, or an empty string."""
    try:
        widget = root.focus_get()
    except (KeyError, AttributeError):
        widget = None
    if widget is None:
        return ""
    try:
        return widget.winfo_class()
    except Exception:  # noqa: BLE001 - a destroyed widget during a key event
        return ""


class Shortcuts:
    """Map key names to callbacks.

    ``keymap`` keys are lowercase Tk keysyms: ``space``, ``1`` … ``4``, ``r``,
    ``s``, ``m``, ``escape``.
    """

    def __init__(self, root, keymap: dict[str, Callable[[], None]]) -> None:
        self.root = root
        self.keymap = keymap

    def install(self) -> None:
        self.root.bind("<KeyPress>", self._on_key, add="+")

    def _on_key(self, event):
        key = (event.keysym or "").lower()
        handler = self.keymap.get(key)
        if handler is None:
            return None
        # Leave Ctrl/Alt combinations to the widget and menu bindings.
        if event.state & 0x4 or event.state & 0x8:
            return None
        widget_class = focused_class(self.root)
        if key == "escape":
            handler()
            return "break"
        if widget_class in BUTTON_CLASSES and key == "space":
            # Space activates the focused button; keep that behaviour.
            return None
        if widget_class in TYPING_CLASSES:
            return None
        handler()
        return "break"
