"""The Lingua Lab main window."""
from __future__ import annotations

import json
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core.conjugation import Conjugator
from core.decks import DEFAULT_LANGUAGE, Card, DeckCatalog, catalog
from core.dictionary import DictionaryIndex
from core.frequency import FrequencyIndex
from core.exchange import (
    BackupError,
    create_backup,
    deck_json,
    inspect_backup,
    progress_json,
    restore_backup,
    write_text,
)
from core.jobs import JobRunner
from core.legacy import LegacyError, import_v01
from core.paths import backups_dir, database_path, dictionaries_dir, exports_dir, frequency_dir, legacy_profile_path
from core.exchange import card_id_for
from core.scheduler import Rating, Scheduler, scheduler_status, select_scheduler
from core.storage import Storage
from core.study import StudySession
from core.textnorm import compare_words, comparison_text
from engine.prompts import LEVELS, MODES, SCENARIOS
from engine.pronounce import PhonemeScorer
from engine.providers import ENGINES
from engine.speech import STT_VALUES, TTS_VALUES, SpeechConfig, SpeechError, SpeechService
from engine.vad import analyze_wav, wave_shapes
from ui.conjugation import ConjugationView
from ui.dialogs import ImportDialog, LookupDialog
from ui.media import MediaView
from ui.progress import ALL_DECKS, ProgressView
from ui.reader import ReaderView
from ui.stories import StoryView
from ui.shortcuts import Shortcuts
from ui.theme import PALETTE, apply_style
from ui.views import ConnectView, PracticeView, TutorView
from ui.widgets import Widgetkit

TITLE = "Lingua Lab · Local language studio"
DEFAULT_ENGINE = next(iter(ENGINES))


class LinguaLab:
    """Native study window: tutor, offline practice and provider settings."""

    def __init__(
        self,
        root: tk.Tk,
        path=None,
        *,
        clock=None,
        db_path=None,
        catalog_override: DeckCatalog | None = None,
        scheduler: Scheduler | None = None,
    ) -> None:
        self.root = root
        self.clock = clock or time.time
        self.is_mac = sys.platform == "darwin"
        self.db_path = Path(db_path) if db_path else self._derive_db_path(path)
        self.legacy_path = self._derive_legacy_path(path)
        self.catalog = catalog_override or catalog()
        self.messages: dict[tuple, list] = {}
        self.jobs = JobRunner()
        self.busy = False
        self._handlers: dict[int, object] = {}
        self._alive = True
        self.link_status = "Not tested"
        self.legacy_note = ""
        self.last_reply: tuple | None = None
        self._record_target = ""
        self._record_callback = None
        self._lookup = None
        self._onboarded_done = False
        self.companion = None

        self.store = Storage(self.db_path, self.clock)
        self.scheduler_pref = str(self.store.get_setting("scheduler", "auto"))
        self.scheduler = scheduler or select_scheduler(self.scheduler_pref)
        self.session = StudySession(self.store, self.catalog, self.scheduler, self.clock)
        self.speech_config = SpeechConfig.from_settings(self.store.get_setting("speech"))
        self.speech = SpeechService(self.speech_config)
        self.phonemes = PhonemeScorer()
        self.last_score = None
        self.last_wave: dict = {}
        self.last_vad: dict = {}
        self.speech_jobs = JobRunner()
        self._speech_handlers: dict[int, object] = {}
        self._speech_cancel: threading.Event | None = None
        self._speech_cancels: set[threading.Event] = set()
        self.import_legacy_if_needed()
        self._onboarded_done = self.store.get_setting("onboarded") is not None

        saved = self.store.settings()
        self.providers = dict(saved.get("providers") or {})
        self.configs = self.providers
        self.tokens: dict[str, str] = {}
        self.dictionary = DictionaryIndex(saved.get("dictionary_dir") or dictionaries_dir())
        self.frequency = FrequencyIndex(saved.get("frequency_dir") or frequency_dir())
        self.conjugator = Conjugator()

        root.title(TITLE)
        root.geometry("1010x780")
        root.minsize(740, 680)
        root.configure(bg=PALETTE.bg)
        self.palette = PALETTE
        self.family = tkfont.nametofont("TkDefaultFont").actual("family")
        root.option_add("*TCombobox*Listbox.font", (self.family, 11))
        self.kit = Widgetkit(self.family, PALETTE)
        apply_style(root, self.family, PALETTE)

        self.language = tk.StringVar(value=self._saved_language(saved))
        self.active_language = self.language.get()
        self.level = tk.StringVar(value=saved.get("level") if saved.get("level") in LEVELS else LEVELS[0])
        self.mode = tk.StringVar(value=MODES[0])
        saved_scenario = saved.get("scenario")
        self.scenario = tk.StringVar(value=saved_scenario if saved_scenario in SCENARIOS else SCENARIOS[0])
        topics = self.session.topics(self.active_language)
        saved_topic = saved.get("topic")
        self.topic = tk.StringVar(value=saved_topic if saved_topic in topics else (topics[0] if topics else "First words"))
        saved_engine = saved.get("engine", DEFAULT_ENGINE)
        self.engine = tk.StringVar(value=saved_engine if saved_engine in ENGINES else DEFAULT_ENGINE)
        self.last_engine = self.engine.get()
        self.endpoint = tk.StringVar()
        self.model = tk.StringVar()
        self.token = tk.StringVar()
        self.drill = tk.StringVar(value=saved.get("drill") if saved.get("drill") in ("Flashcards", "Cloze", "Dictation") else "Flashcards")
        self.show_corrections = tk.BooleanVar(value=bool(saved.get("show_corrections", True)))
        self.tts_choice = tk.StringVar(value=_choice(self.speech_config.tts_engine, TTS_VALUES, "Auto"))
        self.stt_choice = tk.StringVar(value=_choice(self.speech_config.stt_engine, STT_VALUES, "Auto"))
        self.piper_model = tk.StringVar(value=self.speech_config.piper_model)
        self.kokoro_voice = tk.StringVar(value=self.speech_config.kokoro_voice)
        self.stt_model = tk.StringVar(value=self.speech_config.stt_model)
        self.input_device = tk.StringVar(value=self.speech_config.input_device)

        self.setup_shell()
        self.tutor = TutorView(self, self.tutor_panel)
        self.practice = PracticeView(self, self.practice_panel)
        self.progress_view = ProgressView(self, self.progress_panel)
        self.connect = ConnectView(self, self.connect_panel)
        self.conjugation_view = ConjugationView(self, self.conjugation_panel)
        self.story_view = StoryView(self, self.stories_panel)
        self.reader_view = ReaderView(self, self.reader_panel)
        self.media_view = MediaView(self, self.media_panel)
        self.expose_widgets()

        self.connect.load_engine(self.last_engine)
        self.activate_language()
        self.install_shortcuts()
        self.tabs.bind("<<NotebookTabChanged>>", lambda _: self.on_tab_changed())
        self._after_id = self.root.after(75, self.process_jobs)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.tabs.select(self.practice_panel)
        self.connect.update_packs()
        if not self._onboarded_done:
            self.practice.show_first_run()
        if self.legacy_note:
            self.set_status(self.legacy_note)

    # -- paths and first run ----------------------------------------------
    @staticmethod
    def _derive_db_path(path) -> Path:
        if path is None:
            return database_path()
        path = Path(path)
        return path.with_suffix(".db") if path.suffix == ".json" else path

    @staticmethod
    def _derive_legacy_path(path) -> Path:
        if path is None:
            return legacy_profile_path()
        path = Path(path)
        return path if path.suffix == ".json" else path / "progress.json"

    def import_legacy_if_needed(self) -> None:
        try:
            report = import_v01(self.store, self.catalog, self.legacy_path, clock=self.clock)
        except (LegacyError, OSError) as exc:
            self.legacy_note = f"The v0.1 profile could not be imported: {exc}"
            return
        if report.found and not report.already_imported:
            self.legacy_note = (
                f"Imported {report.imported_cards} card schedules from the v0.1 profile. "
                f"Backup: {report.backup.name if report.backup else 'not written'}."
            )
            if report.skipped_cards:
                self.legacy_note += f" {report.skipped_cards} cards were not recognised."

    def _saved_language(self, saved: dict) -> str:
        names = self.catalog.languages()
        saved_language = saved.get("language")
        if isinstance(saved_language, str) and saved_language.strip():
            return saved_language.strip()[:65]
        return DEFAULT_LANGUAGE if DEFAULT_LANGUAGE in names else (names[0] if names else DEFAULT_LANGUAGE)

    # -- state -------------------------------------------------------------
    @property
    def scheduler_name(self) -> str:
        return self.scheduler.name

    def key(self) -> tuple:
        return (
            self.active_language,
            self.level.get(),
            self.mode.get(),
            self.scenario.get() if self.mode.get() == "Role-play" else "",
        )

    # -- layout ------------------------------------------------------------
    def setup_shell(self) -> None:
        header = tk.Frame(self.root, bg=PALETTE.dark, padx=25, pady=16)
        header.pack(fill="x")
        self.kit.label(header, "L I N G U A   L A B", 21, "#ffffff", PALETTE.dark, "bold").pack(anchor="w")
        self.kit.label(header, "YOUR LOCAL LANGUAGE STUDIO", 9, "#b4d4c0", PALETTE.dark, "bold").pack(anchor="w", pady=(2, 0))

        bar = ttk.Frame(self.root, padding=(22, 12))
        bar.pack(fill="x")
        self.kit.label(bar, "LANGUAGE", 9, PALETTE.muted, weight="bold").pack(side="left", padx=(0, 6))
        self.lang_box = self.kit.combo(bar, self.language, [*self.catalog.languages(), "＋ Other language…"], 27, self.choose_language)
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
        self.progress_panel = ttk.Frame(self.tabs, padding=14)
        self.connect_panel = ttk.Frame(self.tabs, padding=14)
        self.conjugation_panel = ttk.Frame(self.tabs, padding=14)
        self.stories_panel = ttk.Frame(self.tabs, padding=14)
        self.reader_panel = ttk.Frame(self.tabs, padding=14)
        self.media_panel = ttk.Frame(self.tabs, padding=14)
        for panel, title in (
            (self.tutor_panel, "01  AI tutor"),
            (self.practice_panel, "02  Offline practice"),
            (self.progress_panel, "03  Progress"),
            (self.connect_panel, "04  Connection"),
            (self.conjugation_panel, "05  Conjugation"),
            (self.stories_panel, "06  Stories"),
            (self.reader_panel, "07  Reader"),
            (self.media_panel, "08  Media"),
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
        self.drill_box = self.practice.drill_box
        self.engine_box = self.connect.engine_box
        self.model_box = self.connect.model_box
        self.scan_button = self.connect.scan_button
        self.test_button = self.connect.test_button
        self.conn_note = self.connect.conn_note

    def install_shortcuts(self) -> None:
        self.shortcuts = Shortcuts(
            self.root,
            {
                "space": self.shortcut_reveal,
                "1": lambda: self.shortcut_rate(Rating.AGAIN),
                "2": lambda: self.shortcut_rate(Rating.HARD),
                "3": lambda: self.shortcut_rate(Rating.GOOD),
                "4": lambda: self.shortcut_rate(Rating.EASY),
                "r": lambda: self.shortcut_audio(slow=False),
                "s": lambda: self.shortcut_audio(slow=True),
                "m": self.shortcut_speak,
                "l": self.lookup,
                "escape": self.escape,
            },
        )
        self.shortcuts.install()

    def on_tab_changed(self) -> None:
        try:
            selected = self.tabs.index(self.tabs.select())
            if selected == self.tabs.index(self.progress_panel):
                self.progress_view.refresh()
            elif selected == self.tabs.index(self.reader_panel):
                self.reader_view.refresh_text()
        except (tk.TclError, ValueError):
            pass

    def practice_active(self) -> bool:
        try:
            return self.tabs.select() == str(self.practice_panel)
        except tk.TclError:
            return False

    def shortcut_reveal(self) -> None:
        if self.practice_active() and not self.practice.back.cget("text"):
            self.practice.reveal()

    def shortcut_rate(self, rating: Rating) -> None:
        if self.practice_active() and self.practice.back.cget("text"):
            self.practice.rate(rating)

    def shortcut_audio(self, slow: bool) -> None:
        card = self.practice.current_card() if self.practice_active() else None
        if card is not None:
            self.speak(card.back, slow=slow)
        else:
            self.replay_last(slow=slow)

    def shortcut_speak(self) -> None:
        card = self.practice.current_card() if self.practice_active() else None
        if card is not None:
            self.practice.shadow(card)
        else:
            self.shadow_last()

    # Practice state lives in the practice view; expose it for scripts and tests.
    @property
    def quiz(self):
        return self.practice.quiz

    @property
    def q_index(self):
        return self.practice.q_index

    @property
    def q_score(self):
        return self.practice.q_score

    @property
    def pile(self):
        return self.practice.pile

    @property
    def card_index(self):
        return self.practice.card_index

    @property
    def due_count(self):
        return self.practice.due_count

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
        extra = [self.active_language] if self.active_language not in self.catalog.languages() else []
        self.lang_box.configure(values=[*self.catalog.languages(), *extra, "＋ Other language…"])
        topics = self.session.topics(self.active_language)
        self.topic_box.configure(values=topics)
        if self.topic.get() not in topics:
            self.topic.set(topics[0] if topics else "First words")
        self.practice.reset()
        self.change_context()

    def change_context(self) -> None:
        self.tutor.scene_box.state(["!disabled"] if self.mode.get() == "Role-play" else ["disabled"])
        self.tutor.render()
        self.save()

    def set_status(self, text: str, error: bool = False) -> None:
        self.tutor.set_status(text, error)

    def escape(self) -> None:
        if self.speech.recording():
            self.speech.cancel_recording()
            self.practice.set_recording(False)
            self.set_status("Recording discarded.")
            return
        if self.speech_jobs.busy or self.speech.speaking():
            self.cancel_speech()
            self.set_status("Speech stopped.")
            return
        if self.busy:
            self.cancel()
            self.set_status("Cancelled.")

    # -- speech ------------------------------------------------------------
    def locale(self) -> str:
        deck = self.catalog.deck(self.active_language)
        return deck.target_locale if deck else (self.active_language or "en")

    def spoken_part(self, reply) -> str:
        """The part of a tutor reply that is in the target language."""
        if reply.data:
            if reply.kind == "roleplay":
                return (reply.data.get("reply") or reply.text).strip()
            if reply.kind == "correction":
                return (reply.data.get("corrected") or reply.text).strip()
        return reply.text.strip()

    def save_speech(self) -> None:
        config = SpeechConfig(
            tts_engine=TTS_VALUES.get(self.tts_choice.get(), "auto"),
            piper_model=self.piper_model.get().strip(),
            kokoro_voice=self.kokoro_voice.get().strip() or "af_heart",
            stt_engine=STT_VALUES.get(self.stt_choice.get(), "auto"),
            stt_model=self.stt_model.get().strip(),
            whisper_binary=self.speech_config.whisper_binary,
            cache_limit_mb=self.speech_config.cache_limit_mb,
            input_device=self.input_device.get().strip(),
        )
        self.speech_config = config
        self.speech.config = config
        try:
            self.store.set_setting("speech", config.to_settings())
        except (OSError, ValueError) as exc:
            self.set_status(f"Could not save speech settings: {exc}", error=True)

    def run_speech_job(self, work, done) -> None:
        generation = self.speech_jobs.submit(work, "speech")
        self._speech_handlers[generation] = done

    def cancel_speech(self) -> None:
        for cancel in [*self._speech_cancels]:
            cancel.set()
        self._speech_cancels.clear()
        if self._speech_cancel is not None:
            self._speech_cancel.set()
        self.speech_jobs.cancel()
        self._speech_handlers.clear()
        self.speech.stop()
        self.speech.cancel_recording()
        self.practice.set_recording(False)

    def speak(self, text: str, slow: bool = False, note_owner=None) -> None:
        text = " ".join((text or "").split())[:600]
        if not text:
            self.set_status("There is nothing to speak yet.", error=True)
            return
        self.speech.stop()
        cancel = threading.Event()
        self._speech_cancel = cancel
        self._speech_cancels.add(cancel)
        speed = 0.75 if slow else 1.0
        locale = self.locale()

        def work():
            try:
                result = self.speech.synthesize(text, locale, speed, cancel)
                if result.ok and not cancel.is_set():
                    self.speech.play(result.path)
                return result
            finally:
                self._speech_cancels.discard(cancel)

        def done(result, error):
            if error:
                self.set_status(error, error=True)
                return
            if not result.ok:
                self.set_status(result.message, error=True)
                if note_owner is not None and hasattr(note_owner, "note"):
                    note_owner.note.configure(text=result.message)
                return
            suffix = " at 0.75× speed" if slow else ""
            self.set_status(f"Playing with {result.engine}{suffix}.")

        self.run_speech_job(work, done)

    def replay_last(self, slow: bool = False) -> None:
        if not self.last_reply or not self.last_reply[1]:
            self.set_status("No tutor reply to replay yet. Ask the tutor first.", error=True)
            return
        self.speak(self.last_reply[1], slow=slow)

    def shadow_last(self) -> None:
        if not self.last_reply or not self.last_reply[1]:
            self.set_status("No tutor reply to shadow yet. Ask the tutor first.", error=True)
            return
        self.record_and_compare(self.last_reply[1])

    def record_and_compare(self, target: str, on_result=None) -> None:
        if not (target or "").strip():
            self.set_status("There is nothing to compare yet.", error=True)
            return
        if self.speech.recording():
            self.finish_recording(target, on_result)
            return
        self.speech.stop()
        try:
            self.speech.start_recording()
        except SpeechError as exc:
            self.practice.set_recording(False)
            self.set_status(str(exc), error=True)
            return
        self._record_target = target
        self._record_callback = on_result
        self.practice.set_recording(True)
        self.set_status("Recording… press M again or Esc to stop.")

    def toggle_recording(self, target: str | None = None, on_result=None) -> None:
        self.record_and_compare(target or (self.last_reply[1] if self.last_reply else ""), on_result)

    def finish_recording(self, target: str | None = None, on_result=None) -> None:
        try:
            path = self.speech.stop_recording()
        except SpeechError as exc:
            self.practice.set_recording(False)
            self.set_status(str(exc), error=True)
            return
        finally:
            self.practice.set_recording(False)
        if path is None:
            return
        target = target or self._record_target
        callback = on_result or self._record_callback
        cancel = threading.Event()
        self._speech_cancel = cancel
        self._speech_cancels.add(cancel)
        locale = self.locale()

        def work():
            try:
                result = self.speech.transcribe(path, locale, cancel)
                shapes, measurement, score = {}, {}, None
                if result.ok:
                    shapes = wave_shapes(path)
                    measurement = analyze_wav(path)
                    score = self.phonemes.score(target, result.text, locale)
                return result, shapes, measurement, score
            finally:
                self._speech_cancels.discard(cancel)
                path.unlink(missing_ok=True)  # raw audio is discarded by default

        def done(payload, error):
            if error:
                self.set_status(error, error=True)
                return
            result, shapes, measurement, score = payload
            if not result.ok:
                self.set_status(result.message, error=True)
                return
            comparison = compare_words(target, result.text)
            self.last_score = score
            self.last_wave = shapes
            self.last_vad = measurement
            message = comparison_text(comparison)
            if score is not None:
                message += "  ·  " + score.message
            self.set_status(message)
            if callback is not None:
                callback(result, comparison)

        self.set_status("Transcribing…")
        self.run_speech_job(work, done)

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
        for view in (self.tutor, self.connect, self.story_view):
            view.set_busy(busy)

    def cancel(self) -> None:
        self.jobs.cancel()
        self._handlers.clear()
        self.busy = False
        self.apply_busy(False)

    def process_jobs(self) -> None:
        if not self._alive:
            return
        try:
            result = self.jobs.poll()
            if result is not None and not result.cancelled:
                done = self._handlers.pop(result.generation, None)
                self.busy = False
                self.apply_busy(False)
                if done is not None:
                    try:
                        done(result.value, result.error)
                    except tk.TclError:
                        pass
            speech = self.speech_jobs.poll()
            if speech is not None and not speech.cancelled:
                done = self._speech_handlers.pop(speech.generation, None)
                if done is not None:
                    try:
                        done(speech.value, speech.error)
                    except tk.TclError:
                        pass
        finally:
            if self._alive:
                try:
                    self._after_id = self.root.after(75, self.process_jobs)
                except tk.TclError:
                    self._after_id = None

    # -- settings ----------------------------------------------------------
    def current_server(self) -> tuple[str, str, str]:
        return self.engine.get(), self.endpoint.get(), self.token.get()

    def save(self) -> None:
        self.connect.save_engine(self.last_engine)
        try:
            self.store.set_settings(
                {
                    "language": self.active_language,
                    "level": self.level.get(),
                    "engine": self.engine.get(),
                    "scenario": self.scenario.get(),
                    "topic": self.topic.get(),
                    "drill": self.drill.get(),
                    "show_corrections": bool(self.show_corrections.get()),
                    "providers": self.providers,
                    "scheduler": self.scheduler_pref,
                    "dictionary_dir": str(self.dictionary.directory) if self.dictionary.directory else "",
                    "frequency_dir": str(self.frequency.directory) if self.frequency.directory else "",
                }
            )
        except (OSError, ValueError) as exc:
            self.set_status(f"Could not save settings: {exc}", error=True)

    # -- data tools --------------------------------------------------------
    def open_import(self, path=None, *, reimport: bool = False) -> None:
        if self.busy:
            return
        if path is None:
            path = filedialog.askopenfilename(
                parent=self.root,
                title="Import cards",
                filetypes=[("Card files", "*.csv *.apkg *.txt"), ("CSV", "*.csv"), ("Anki package", "*.apkg")],
            )
            if not path:
                return
        from core.exchange import preview_apkg, preview_csv

        language = self.active_language
        existing = [*self.catalog.cards(language, self.topic.get()), *self.session.cards(language, self.topic.get())]
        suffix = Path(path).suffix.lower()
        self.set_status(f"Reading {Path(path).name}…")

        def work():
            if suffix == ".apkg":
                return preview_apkg(path, existing=existing)
            return preview_csv(path, existing=existing)

        def done(preview, error):
            if error:
                self.set_status(error, error=True)
                messagebox.showerror("Import failed", error, parent=self.root)
                return
            self._import_dialog = ImportDialog(
                self, preview, language=language, existing=existing, on_commit=self.finish_import, reimport=reimport
            )

        self.run_job(work, done, label="import-preview")

    def finish_import(self, result) -> None:
        self.topic.set(result.topic)
        self.activate_language()
        self.topic_box.configure(values=self.session.topics(self.active_language))
        self.progress_view.refresh()
        self.set_status(
            f"Imported {result.added} card(s) into {result.topic}; {result.skipped} skipped."
        )

    def lookup(self, phrase: str | None = None, context: str = "") -> None:
        """Look up a selected word or the current card without blocking study."""
        if phrase is None:
            phrase = self.practice.example_selection() if self.practice_active() else ""
            if not phrase:
                phrase = self.tutor.selected_text()
            if not phrase and self.practice_active():
                card = self.practice.current_card()
                phrase = card.back if card else ""
        if not context:
            history = self.messages.get(self.key()) or []
            context = "\n".join(text for role, text in history[-4:] if role == "assistant")
        self._lookup = LookupDialog(self, phrase or "", context)

    def review_weakest(self) -> None:
        language = self.active_language
        rows = self.store.weakest_cards(language=language, limit=20)
        wanted = [row["card_id"] for row in rows]
        cards = []
        for topic in self.session.topics(language):
            for card in self.session.cards(language, topic):
                if card.id in wanted:
                    cards.append(card)
        cards.sort(key=lambda card: wanted.index(card.id))
        if not cards:
            self.set_status("No reviewed cards yet. Study a few cards, then the weakest list can start a round.")
            return
        self.practice.set_pile(cards)
        self.tabs.select(self.practice_panel)
        self.set_status(f"Weakest-cards round: {len(cards)} card(s).")

    def word_badge(self, word: str) -> str:
        return self.frequency.badge(self.locale(), word)

    def word_status(self, word: str) -> str:
        return self.store.word_status(self.active_language, word)

    def set_word_status(self, word: str, status: str) -> str:
        stored = self.store.set_word_status(self.active_language, word, status)
        self.progress_view.refresh()
        return stored

    def add_card(
        self, front: str, back: str, tag: str = "lookup", *, audio: str = "", image: str = "", language: str | None = None
    ) -> int:
        front = " ".join((front or "").split())[:500]
        back = " ".join((back or "").split())[:500]
        if not front or not back:
            return 0
        language = language or self.active_language
        card = {
            "id": card_id_for(language, front, back),
            "front": front,
            "back": back,
            "accept": [],
            "tags": [tag],
            "audio": audio,
            "image": image,
        }
        added, _skipped = self.store.add_cards([card], "imported", language, "Imported", tag)
        if added:
            self.topic_box.configure(values=self.session.topics(language))
            self.set_status(f"Added “{back}” to the Imported deck.")
            self.progress_view.refresh()
        return added

    def open_ai_setup(self) -> None:
        self.tabs.select(self.connect_panel)
        self.set_status("Set up a local model here. Offline practice keeps working without one.")

    def mark_onboarded(self) -> None:
        if self._onboarded_done:
            return
        self._onboarded_done = True
        try:
            self.store.set_setting("onboarded", True)
        except (OSError, ValueError):
            pass

    def export_deck(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export deck",
            initialdir=str(exports_dir()),
            initialfile=f"{self.active_language.split(' (')[0].lower().replace(' ', '-')}-deck.json",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        extra = [
            Card(id=item["card_id"], front=item["front"], back=item["back"], accept=tuple(item["accept"]),
                 tags=tuple(item["tags"]), deck_id="imported", language=self.active_language)
            for item in self.store.imported_cards(self.active_language)
        ]
        try:
            data = deck_json(self.catalog, self.active_language, extra=extra)
            write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        except (OSError, ValueError) as exc:
            self.set_status(f"Export failed: {exc}", error=True)
            return
        self.set_status(f"Deck exported to {path}.")

    def export_progress(self, fmt: str = "json") -> None:
        from core.exchange import progress_csv

        suffix = ".csv" if fmt == "csv" else ".json"
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export progress",
            initialdir=str(exports_dir()),
            initialfile=f"lingua-lab-progress{suffix}",
            defaultextension=suffix,
            filetypes=[("CSV", "*.csv")] if fmt == "csv" else [("JSON", "*.json")],
        )
        if not path:
            return
        truncated = False
        try:
            if fmt == "csv":
                write_text(path, progress_csv(self.store, self.active_language))
                truncated = self.store.review_count(self.active_language) > 20_000
            else:
                data = progress_json(self.store, self.catalog, self.active_language)
                write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                truncated = bool(data.get("reviews_truncated"))
        except OSError as exc:
            self.set_status(f"Export failed: {exc}", error=True)
            return
        note = " Only the newest 20,000 reviews were included." if truncated else ""
        self.set_status(f"Progress exported to {path}.{note}")

    def make_backup(self) -> None:
        try:
            path = create_backup(self.store, self.catalog, backups_dir(), self.clock)
        except OSError as exc:
            messagebox.showerror("Backup failed", str(exc), parent=self.root)
            return
        messagebox.showinfo(
            "Backup created",
            f"Saved a checked copy of your study data:\n{path}\n\nIt contains no tokens or chat transcripts.",
            parent=self.root,
        )
        self.connect.data_note.configure(text=f"Last backup: {path.name}", fg=self.palette.green)

    def restore(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Restore a backup",
            initialdir=str(backups_dir()),
            filetypes=[("Lingua Lab backup", "*.zip")],
        )
        if not path:
            return
        try:
            info = inspect_backup(path)
        except BackupError as exc:
            messagebox.showerror("Restore failed", str(exc), parent=self.root)
            return
        if not messagebox.askyesno(
            "Restore backup",
            f"Replace the current study data with this backup?\n\n{info.manifest.get('cards_learned', 0)} cards learned, "
            f"{info.manifest.get('reviews', 0)} reviews, made {info.manifest.get('created_iso', 'earlier')}.\n"
            "A copy of the current database is kept next to it.",
            parent=self.root,
        ):
            return
        was_running = self.companion is not None and self.companion.running
        companion_host = self.companion.host if was_running else ""
        companion_port = self.companion.port if was_running else 0
        companion_token = self.companion.api.token if was_running else ""
        if self.companion is not None:
            self.companion.stop()
            self.companion = None
        self.practice.stop_timers()
        self.store.close()
        restored = False
        try:
            restore_backup(path, self.db_path, self.clock)
            restored = True
        except (BackupError, OSError) as exc:
            messagebox.showerror("Restore failed", str(exc), parent=self.root)
        self.reopen_store()
        if was_running:
            try:
                from server.api import CompanionAPI
                from server.app import CompanionServer

                api = CompanionAPI(
                    self.store,
                    self.catalog,
                    self.scheduler,
                    companion_token,
                    self.clock,
                    language=self.active_language,
                )
                self.companion = CompanionServer(api, companion_host, companion_port)
                self.companion.start()
            except Exception as exc:  # noqa: BLE001 - optional server must not break restore
                self.companion = None
                if restored:
                    self.set_status(f"Backup restored, but the phone server did not restart: {exc}", error=True)
                else:
                    self.set_status("Restore failed. Your current data is unchanged.", error=True)
                return
        if restored:
            self.set_status("Backup restored.")
        else:
            self.set_status("Restore failed. Your current data is unchanged.", error=True)

    def reopen_store(self) -> None:
        self.store = Storage(self.db_path, self.clock)
        self.scheduler_pref = str(self.store.get_setting("scheduler", "auto"))
        self.scheduler = select_scheduler(self.scheduler_pref)
        self.session = StudySession(self.store, self.catalog, self.scheduler, self.clock)
        saved = self.store.settings()
        self.providers = dict(saved.get("providers") or {})
        self.configs = self.providers
        if saved.get("level") in LEVELS:
            self.level.set(saved["level"])
        self.activate_language()
        self.connect.load_engine(self.last_engine)
        self.progress_view.refresh()

    def scheduler_summary(self) -> str:
        status = scheduler_status()
        return status["name"]

    def close(self) -> None:
        self._alive = False
        if getattr(self, "_after_id", None) is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self.practice.stop_timers()
        self.cancel_speech()
        if getattr(self, "media_view", None) is not None:
            self.media_view.stop()
        if getattr(self, "companion", None) is not None:
            self.companion.stop()
            self.companion = None
        self.save()
        self.dictionary.close()
        self.store.close()
        self.root.destroy()


def _choice(value: str, mapping: dict[str, str], default: str) -> str:
    for label, stored in mapping.items():
        if stored == value:
            return label
    return default


def main() -> None:
    root = tk.Tk()
    LinguaLab(root)
    root.mainloop()


__all__ = ["LinguaLab", "main"]
