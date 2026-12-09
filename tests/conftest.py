"""Shared fixtures. No network and no display are needed to import these."""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.decks import catalog  # noqa: E402
from core.storage import Storage  # noqa: E402

NOW = 1_700_000_000  # 2023-11-14 22:13:20 UTC


@pytest.fixture(scope="session")
def gui_root():
    """One Tk root for the whole run.

    Tk on macOS aborts when a test process creates and destroys many roots.
    Keep one hidden root and give each test its own Toplevel instead.
    """
    if not (os.environ.get("DISPLAY") or os.environ.get("LINGUA_GUI_TEST")):
        pytest.skip("no graphical session")
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def clock():
    """A mutable clock: ``clock.now`` drives every timestamp."""
    class Clock:
        now = float(NOW)

        def __call__(self) -> float:
            return self.now

        def advance(self, seconds: float) -> float:
            self.now += seconds
            return self.now

    return Clock()


@pytest.fixture
def deck_catalog():
    return catalog()


@pytest.fixture
def store(tmp_path, clock):
    database = Storage(tmp_path / "lingua_lab.db", clock=clock)
    yield database
    database.close()
