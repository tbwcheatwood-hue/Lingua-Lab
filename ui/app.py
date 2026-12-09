"""The Lingua Lab main window."""
from __future__ import annotations

import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk

from core.decks import LANGUAGES
from core.jobs import JobRunner
from core.paths import profile_path
from core.profile import Profile
from core.scheduler import CardState
from engine.prompts import LEVELS, MODES, SCENARIOS
from engine.providers import ENGINES
from ui.shortcuts import Shortcuts
from ui.theme import PALETTE, apply_style
from ui.views import ConnectView, PracticeView, TutorView
from ui.widgets import Widgetkit

TITLE = "Lingua Lab · Local language studio"
DEFAULT_ENGINE = next(iter(ENGINES))


class LinguaLab:
    """Native study window: tutor, offline practice and provider settings."""

    def __init__(self, root: tk.Tk, path=None, *, clock=None, db_path=None, data_dir=None) -> None:
        self.root = root
        self.clock = clock or time.time
        self.is_mac = sys.platform == "darwin"
        self.profile = Profile(Path(path) if path else profile_path())
        self.data = self.profile.data
        self.messages: dict[tuple, list] = {}
        self.jobs = JobRunner()
        self.busy = False
        self._handlers: dict[int, object] = {}
        self._alive = True
        self.link_status = "Not tested"

        root.title(TITLE)
        root.geometry("1010x760")
        root.minsize(740, 660)
        root.configure(bg=PALETTE.bg)
        self.palette = PALETTE
        self.family = tkfont.nametofont("TkDefaultFont").actual("family")
        root.option_add("*TCombobox*Listbox.font", (self.family, 11))
        self.kit = Widgetkit(self.family, PALETTE)
        apply_style(root, self.family, PALETTE)

        self.language = tk.StringVar(value=self._saved_language())
        self.active_language = self.language.get()
        self.level = tk.StringVar(value=self.data.get("level", LEVELS[0]))
        self.mode = tk.StringVar(value=MODES[0])
        self.scenario = tk.StringVar(value=SCENARIOS[0])
        self.topic = tk.StringVar(value="First words")
        saved_engine = self.data.get("engine", DEFAULT_ENGINE)
        self.engine = tk.StringVar(value=saved_engine if saved_engine in ENGINES else DEFAULT_ENGINE)
        self.last_engine = self.engine.get()
        self.endpoint = tk.StringVar()
        self.model = tk.StringVar()
        self.token = tk.StringVar()
        self.tokens: dict[str, str] = {}
        self.configs = self.data.setdefault("servers", {})

        self.setup_shell()
        self.tutor = TutorView(self, self.tutor_panel)
        self.practice = PracticeView(self, self.practice_panel)
        self.connect = ConnectView(self, self.connect_panel)
        self.expose_widgets()

        self.connect.load_engine(self.last_engine)
        self.activate_language()
        self.install_shortcuts()
        self.root.after(75, self.process_jobs)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # -- state -------------------------------------------------------------
    def _saved_language(self) -> str:
        saved = self.data.get("language")
        if isinstance(saved, str) and (saved in LANGUAGES or saved.strip()):
            return saved.strip()[:65] or next(iter(LANGUAGES))
        return next(iter(LANGUAGES))

    def state_from_record(self, record: dict) -> CardState:
        return CardState(
            step=int(record.get("step", 0)),
            interval=float(record.get("interval", 0.0)),
            ease=float(record.get("ease", 2.5)),
            lapses=int(record.get("lapses", 0)),
            reps=int(record.get("reps", 0)),
            due=int(record.get("due", 0)),
            last_review=int(record.get("last_review", 0)),
        )

    def record_from_state(self, state: CardState) -> dict:
        return {
            "step": state.step,
            "due": int(state.due),
            "interval": float(state.interval),
            "ease": state.ease,
            "lapses": state.lapses,
            "reps": state.reps,
            "last_review": state.last_review,
        }

    # -- layout ------------------------------------------------------------
    def setup_shell(self) -> None:
        header = tk.Frame(self.root, bg=PALETTE.dark, padx=25, pady=16)
        header.pack(fill="x")
        self.kit.label(header, "L I N G U A   L A B", 21, "#ffffff", PALETTE.dark, "bold").pack(anchor="w")
        self.kit.label(header, "YOUR LOCAL LANGUAGE STUDIO", 9, "#b4d4c0", PALETTE.dark, "bold").pack(anchor="w", pady=(2, 0))

        bar = ttk.Frame(self.root, padding=(22, 12))
        bar.pack(fill="x")
        self.kit.label(bar, "LANGUAGE", 9, PALETTE.muted, weight="bold").pack(side="left", padx=(0, 6))
        self.lang_box = self.kit.combo(bar, self.language, [*LANGUAGES, "＋ Other language…"], 27, self.choose_language)
        self.lang_box.pack(side="left")
        self.kit.label(bar, "LEVEL", 9, PALETTE.muted, weight="bold").pack(side="left", padx=(13, 6))
        self.lvl_box = self.kit.combo(bar, self.level, LEVELS, 20, self.change_context)
        self.lvl_box.pack(side="left")
        self.badge = self.kit.label(bar, "", 9, PALETTE.muted)
        self.badge.pack(side="right", padx=(6, 0))

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=22, pady=(0, 18))
        self.tutor_panel = ttk.Frame(self.tabs, padding=14)
        self.practice_panel = ttk.Frame(self.tabs, padding=14)
        self.connect_panel = ttk.Frame(self.tabs, padding=14)
        for panel, title in (
            (self.tutor_panel, "01  AI tutor"),
            (self.practice_panel, "02  Offline practice"),
            (self.connect_panel, "03  Connection"),
        ):
            self.tabs.add(panel, text=title)

    def expose_widgets(self) -> None:
        """Keep the v0.1 attribute names for tests and scripts."""
        self.transcript = self.tutor.transcript
        self.draft = self.tutor.draft
        self.status = self.tutor.status
        self.send_button = self.tutor.send_button
        self.start_button = self.tutor.start_button
        self.clear_button = self.tutor.clear_button
        self.mode_box = self.tutor.mode_box
        self.scene_box = self.tutor.scene_box
        self.actions = self.practice.actions
        self.front = self.practice.front
        self.back = self.practice.back
        self.card_tag = self.practice.card_tag
        self.note = self.practice.note
        self.study_card = self.practice.study_card
        self.progress_label = self.practice.progress_label
        self.cards_button = self.practice.cards_button
        self.quiz_button = self.practice.quiz_button
        self.topic_box = self.practice.topic_box
        self.engine_box = self.connect.engine_box
        self.model_box = self.connect.model_box
        self.scan_button = self.connect.scan_button
        self.conn_note = self.connect.conn_note

    # Practice state lives in the practice view; expose it for scripts and tests.
    @property
    def quiz(self):
        return self.practice.quiz

    @quiz.setter
    def quiz(self, value):
        self.practice.quiz = value

    @property
    def q_index(self):
        return self.practice.q_index

    @q_index.setter
    def q_index(self, value):
        self.practice.q_index = value

    @property
    def q_score(self):
        return self.practice.q_score

    @q_score.setter
    def q_score(self, value):
        self.practice.q_score = value

    @property
    def pile(self):
        return self.practice.pile

    @property
    def card_index(self):
        return self.practice.card_index

    @property
    def due_count(self):
        return self.practice.due_count

    def install_shortcuts(self) -> None:
        self.shortcuts = Shortcuts(
            self.root,
            {
                "escape": self.escape,
            },
        )
        self.shortcuts.install()

    # -- language and mode -------------------------------------------------
    def choose_language(self) -> None:
        if self.language.get().startswith("＋"):
            from tkinter.simpledialog import askstring

            answer = askstring(
                "Practice another language",
                "Enter a language or dialect (AI tutor only):",
                parent=self.root,
            )
            answer = " ".join((answer or "").split()).strip()[:65]
            if not answer:
                self.language.set(self.active_language)
                return
            self.language.set(answer)
        self.activate_language()

    def activate_language(self) -> None:
        self.active_language = self.language.get()
        extras = [self.active_language] if self.active_language not in LANGUAGES else []
        self.lang_box.configure(values=[*LANGUAGES, *extras, "＋ Other language…"])
        self.change_context()
        self.practice.reset()

    def key(self) -> tuple:
        return (
            self.active_language,
            self.level.get(),
            self.mode.get(),
            self.scenario.get() if self.mode.get() == "Role-play" else "",
        )

    def change_context(self) -> None:
        self.tutor.scene_box.state(["!disabled"] if self.mode.get() == "Role-play" else ["disabled"])
        self.tutor.render()
        self.save()

    def set_status(self, text: str, error: bool = False) -> None:
        self.tutor.set_status(text, error)

    def escape(self) -> None:
        if self.busy:
            self.cancel()
            self.set_status("Cancelled.")

    # -- jobs --------------------------------------------------------------
    def run_job(self, work, done, label: str = "") -> bool:
        if self.busy:
            return False
        self.busy = True
        self.apply_busy(True)
        generation = self.jobs.submit(work, label)
        self._handlers[generation] = done
        return True

    def apply_busy(self, busy: bool) -> None:
        for view in (self.tutor, self.connect):
            view.set_busy(busy)

    def cancel(self) -> None:
        self.jobs.cancel()
        self._handlers.clear()
        self.busy = False
        self.apply_busy(False)

    def process_jobs(self) -> None:
        if not self._alive:
            return
        result = self.jobs.poll()
        if result is not None and not result.cancelled:
            done = self._handlers.pop(result.generation, None)
            self.busy = False
            self.apply_busy(False)
            if done is not None:
                done(result.value, result.error)
        self.root.after(75, self.process_jobs)

    # -- persistence -------------------------------------------------------
    def current_server(self) -> tuple[str, str, str]:
        return self.engine.get(), self.endpoint.get(), self.token.get()

    def save(self) -> None:
        self.connect.save_engine(self.last_engine)
        self.data.update(language=self.active_language, level=self.level.get(), engine=self.engine.get())
        try:
            self.profile.save()
        except OSError:
            self.set_status("Could not save progress. Check storage permissions.", error=True)

    def close(self) -> None:
        self._alive = False
        self.save()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    LinguaLab(root)
    root.mainloop()


__all__ = ["LinguaLab", "main"]
