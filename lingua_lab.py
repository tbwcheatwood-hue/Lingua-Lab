"""Lingua Lab: native multilingual study desk."""
import json
import os
from pathlib import Path
import queue
import random
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import tkinter.font as tkfont

from engines import ENGINES, LEVELS, MODES, TutorError, models, chat, instruction
from lessons import LANGUAGES, NOTES, TOPICS, deck

BG, CARD, INK, MUTED = "#edf2ee", "#ffffff", "#162e26", "#466358"
DARK, ACCENT, PALE, BORDER = "#183b30", "#195841", "#e0efe5", "#d2e0d6"
GREEN, RED = "#215c44", "#972e3c"
SCENARIOS = ("Order at a café", "Check into a hotel", "Ask for directions", "Meet someone new", "Shop at a market")
LANG_DEFAULT = next(iter(LANGUAGES))
DEFAULT_ENGINE = next(iter(ENGINES))

def profile_path():
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "LinguaLab" / "progress.json"

def read_profile(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def store_profile(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def arrange_deck(cards, records, now):
    return sorted(cards, key=lambda pair: (records.get(pair[0], {}).get("due", 0) > now, records.get(pair[0], {}).get("due", 0)))

def review_record(record, known, now):
    streak = min(7, record.get("step", 0) + 1) if known else 0
    delay = (2 ** (streak - 1) * 86400) if known else 600
    return {"step": streak, "due": int(now + delay)}

class LinguaLab:
    def __init__(self, root, path=None):
        self.root = root
        self.path = path or profile_path()
        self.data = read_profile(self.path)
        self.messages = {}
        self.jobs = queue.Queue()
        self.busy = False
        self.link_status = "Not tested"
        root.title("Lingua Lab · Local language studio")
        root.geometry("1010x760")
        root.minsize(740, 660)
        root.configure(bg=BG)
        self.family = tkfont.nametofont("TkDefaultFont").actual("family")
        root.option_add("*TCombobox*Listbox.font", (self.family, 11))
        self.style()
        self.language = tk.StringVar(value=self.data.get("language", LANG_DEFAULT))
        self.active_language = self.language.get()
        self.level = tk.StringVar(value=self.data.get("level", LEVELS[0]))
        self.mode = tk.StringVar(value=MODES[0])
        self.scenario = tk.StringVar(value=SCENARIOS[0])
        self.topic = tk.StringVar(value=next(iter(TOPICS)))
        self.engine = tk.StringVar(value=self.data.get("engine", DEFAULT_ENGINE))
        if self.engine.get() not in ENGINES:
            self.engine.set(DEFAULT_ENGINE)
        self.last_engine = self.engine.get()
        self.endpoint = tk.StringVar()
        self.model = tk.StringVar()
        self.token = tk.StringVar()
        self.tokens = {}
        self.configs = self.data.setdefault("servers", {})
        self.setup_shell()
        self.build_tutor()
        self.build_practice()
        self.build_connection()
        self.load_engine(self.last_engine)
        self.activate_language()
        self.root.after(75, self.process_jobs)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure(".", font=(self.family, 11), foreground=INK, background=BG)
        s.configure("TFrame", background=BG)
        s.configure("Card.TFrame", background=CARD)
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background="#dce8df", foreground=INK, padding=(18, 11))
        s.map("TNotebook.Tab", background=[("selected", DARK)], foreground=[("selected", "#ffffff")])
        s.configure("TButton", padding=(13, 8), background=PALE, foreground=INK, bordercolor=BORDER)
        s.map("TButton", background=[("disabled", BG), ("active", "#c5e1cf")])
        s.configure("Primary.TButton", background=ACCENT, foreground="#ffffff", bordercolor=ACCENT)
        s.map("Primary.TButton", background=[("disabled", "#557165"), ("active", "#24704f")])
        s.configure("TCombobox", padding=5, fieldbackground=CARD, background=PALE, arrowcolor=INK)
        s.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", INK)])
        s.configure("TEntry", padding=6, fieldbackground=CARD)

    def label(self, parent, text="", size=11, fg=INK, bg=BG, weight="normal", **kwargs):
        return tk.Label(parent, text=text, font=(self.family, size, weight), bg=bg, fg=fg, **kwargs)

    def button(self, parent, text, command, primary=False):
        return ttk.Button(parent, text=text, command=command, style="Primary.TButton" if primary else "TButton")

    def combo(self, parent, variable, options, width=25, callback=None, edit=False):
        box = ttk.Combobox(parent, textvariable=variable, values=options, width=width, state="normal" if edit else "readonly")
        if callback:
            box.bind("<<ComboboxSelected>>", lambda _: callback())
        return box

    def setup_shell(self):
        header = tk.Frame(self.root, bg=DARK, padx=25, pady=16)
        header.pack(fill="x")
        self.label(header, "L I N G U A   L A B", 21, "#ffffff", DARK, "bold").pack(anchor="w")
        self.label(header, "YOUR LOCAL LANGUAGE STUDIO", 9, "#b4d4c0", DARK, "bold").pack(anchor="w", pady=(2, 0))
        bar = ttk.Frame(self.root, padding=(22, 12))
        bar.pack(fill="x")
        self.label(bar, "LANGUAGE", 9, MUTED, weight="bold").pack(side="left", padx=(0, 6))
        languages = [*LANGUAGES, "＋ Other language…"]
        self.lang_box = self.combo(bar, self.language, languages, 27, self.choose_language)
        self.lang_box.pack(side="left")
        self.label(bar, "LEVEL", 9, MUTED, weight="bold").pack(side="left", padx=(13, 6))
        self.lvl_box = self.combo(bar, self.level, LEVELS, 20, self.change_context)
        self.lvl_box.pack(side="left")
        self.badge = self.label(bar, "", 9, MUTED)
        self.badge.pack(side="right", padx=(6, 0))
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=22, pady=(0, 18))
        self.tutor_panel = ttk.Frame(self.tabs, padding=14)
        self.practice_panel = ttk.Frame(self.tabs, padding=14)
        self.connect_panel = ttk.Frame(self.tabs, padding=14)
        for panel, title in [(self.tutor_panel, "01  AI tutor"), (self.practice_panel, "02  Offline practice"), (self.connect_panel, "03  Connection")]:
            self.tabs.add(panel, text=title)

    def choose_language(self):
        if self.language.get().startswith("＋"):
            from tkinter.simpledialog import askstring
            answer = askstring("Practice another language", "Enter a language or dialect (AI tutor only):", parent=self.root)
            answer = " ".join((answer or "").split()).strip()[:65]
            if not answer:
                self.language.set(self.active_language)
                return
            self.language.set(answer)
        self.activate_language()

    def activate_language(self):
        self.active_language = self.language.get()
        extras = [self.active_language] if self.active_language not in LANGUAGES else []
        self.lang_box.configure(values=[*LANGUAGES, *extras, "＋ Other language…"])
        self.change_context()
        self.reset_practice()

    def key(self):
        return (self.active_language, self.level.get(), self.mode.get(), self.scenario.get() if self.mode.get() == "Role-play" else "")

    def build_tutor(self):
        p = self.tutor_panel
        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 10))
        self.mode_box = self.combo(row, self.mode, MODES, 18, self.change_context)
        self.mode_box.pack(side="left")
        self.scene_box = self.combo(row, self.scenario, SCENARIOS, 21, self.change_context)
        self.scene_box.pack(side="left", padx=(8, 0))
        self.clear_button = self.button(row, "New chat", self.new_chat)
        self.clear_button.pack(side="right")
        self.start_button = self.button(row, "Start with AI", self.start_chat)
        self.start_button.pack(side="right", padx=6)
        reading = ttk.Frame(p)
        reading.pack(fill="both", expand=True)
        self.transcript = tk.Text(reading, wrap="word", height=9, font=(self.family, 12), bg=CARD, fg=INK, padx=16, pady=13, relief="flat", highlightbackground=BORDER, highlightthickness=1, state="disabled", selectbackground="#bde2cc")
        scroll = ttk.Scrollbar(reading, orient="vertical", command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scroll.set)
        self.transcript.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.transcript.tag_configure("head", foreground=GREEN, font=(self.family, 9, "bold"), spacing1=6)
        self.transcript.tag_configure("body", spacing3=9)
        self.status = self.label(p, "Ready", fg=MUTED, anchor="w", justify="left", wraplength=680)
        self.status.pack(fill="x", pady=(8, 5))
        composer = ttk.Frame(p)
        composer.pack(fill="x")
        self.draft = tk.Text(composer, height=3, wrap="word", font=(self.family, 12), bg=CARD, fg=INK, padx=8, pady=6, highlightbackground=BORDER, highlightthickness=1, relief="flat", undo=True)
        self.draft.pack(side="left", expand=True, fill="x")
        self.draft.bind("<Control-Return>", lambda _: self.send_chat() or "break")
        if sys.platform == "darwin":
            self.draft.bind("<Command-Return>", lambda _: self.send_chat() or "break")
        self.send_button = self.button(composer, "Send", self.send_chat, True)
        self.send_button.pack(side="right", padx=(8, 0))
        self.label(p, "Type a reply or paste text from your dictation app. Ctrl / ⌘ + Enter sends.", 9, MUTED).pack(anchor="w", pady=(6, 0))

    def change_context(self):
        if self.mode.get() == "Role-play":
            self.scene_box.state(["!disabled"])
        else:
            self.scene_box.state(["disabled"])
        self.render_chat()
        self.save()

    def render_chat(self):
        w = self.transcript
        w.configure(state="normal")
        w.delete("1.0", "end")
        history = self.messages.get(self.key(), [])
        if not history:
            w.insert("end", f"{self.mode.get().upper()} · {self.active_language}\n", "head")
            hint = {
                "Conversation": "Say hello in your target language, or click Start with AI for an opening question.",
                "Role-play": f"Scenario: {self.scenario.get()}. Start with AI or write your first line to begin.",
                "Correct my writing": "Paste or type a sentence or short paragraph. The tutor will suggest a natural rewrite and explain what changed.",
            }[self.mode.get()]
            w.insert("end", hint + "\n\nSet up LM Studio or Ollama in Connection first. Offline practice doesn’t need a model.", "body")
        for role, value in history:
            w.insert("end", ("YOU" if role == "user" else "TUTOR") + "\n", "head")
            w.insert("end", value + "\n", "body")
        w.configure(state="disabled")
        w.see("end")

    def new_chat(self):
        if self.busy:
            return
        if self.messages.get(self.key()) and not messagebox.askyesno("New chat", "Clear this conversation? Your offline progress will stay.", parent=self.root):
            return
        self.messages.pop(self.key(), None)
        self.render_chat()
        self.status.configure(text="Ready for a new conversation.", fg=MUTED)

    def start_chat(self):
        scenario = self.scenario.get()
        starter = f"Start the {scenario} role-play. Say the first line in character." if self.mode.get() == "Role-play" else (
            "Give me one short writing prompt in the target language." if self.mode.get() == "Correct my writing" else
            "Start our practice conversation with one short opening question.")
        self.send_chat(starter)

    def send_chat(self, starter=None):
        if self.busy:
            return
        value = starter or self.draft.get("1.0", "end-1c").strip()
        if not value:
            return
        if len(value) > 5000:
            self.status.configure(text="Please keep each message under 5,000 characters.", fg=RED)
            return
        if not self.model.get().strip():
            self.status.configure(text="Pick a model in the Connection tab first.", fg=RED)
            self.tabs.select(self.connect_panel)
            self.conn_note.configure(text="Refresh models and choose a chat or instruct model.", fg=RED)
            return
        key = self.key()
        sys_prompt = instruction(*key)
        prior = self.messages.get(key, [])
        updated = [*prior, ("user", value)]
        args = (*self.current_server(), self.model.get(), sys_prompt, updated)
        self.messages[key] = updated
        self.render_chat()
        if starter is None:
            self.draft.delete("1.0", "end")
        self.status.configure(text=f"Waiting for {args[0]}… First replies can take a little longer.", fg=MUTED)
        self.save()
        def done(result, error):
            if error:
                self.messages[key] = prior
                if self.key() == key:
                    self.render_chat()
                    if starter is None and not self.draft.get("1.0", "end-1c").strip():
                        self.draft.insert("1.0", value)
                self.status.configure(text=error, fg=RED)
                return
            self.messages[key] = [*updated, ("assistant", result)][-40:]
            self.data.setdefault("ai_replies", {})[key[0]] = self.data.setdefault("ai_replies", {}).get(key[0], 0) + 1
            self.save()
            self.render_chat()
            self.update_progress()
            self.status.configure(text="Ready", fg=MUTED)
        self.run_job(lambda: chat(*args), done)

    def build_practice(self):
        p = self.practice_panel
        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 8))
        self.combo(row, self.topic, tuple(TOPICS), 16, self.reset_practice).pack(side="left")
        self.cards_button = self.button(row, "Flashcards", self.reset_practice)
        self.cards_button.pack(side="left", padx=7)
        self.quiz_button = self.button(row, "Quick quiz", self.start_quiz, True)
        self.quiz_button.pack(side="left")
        self.progress_label = self.label(p, "", 10, MUTED, anchor="w")
        self.progress_label.pack(fill="x", pady=(3, 12))
        self.study_card = ttk.Frame(p, padding=(22, 17), style="Card.TFrame")
        self.study_card.pack(fill="both", expand=True)
        self.card_tag = self.label(self.study_card, "", 10, GREEN, CARD, "bold", anchor="w")
        self.card_tag.pack(fill="x")
        self.front = self.label(self.study_card, "", 25, INK, CARD, "bold", wraplength=650, justify="left", anchor="w")
        self.front.pack(fill="x", pady=(6, 4))
        self.back = self.label(self.study_card, "", 15, GREEN, CARD, wraplength=650, justify="left", anchor="w")
        self.back.pack(fill="x")
        self.actions = ttk.Frame(self.study_card, style="Card.TFrame")
        self.actions.pack(fill="x", pady=(10, 0))
        self.note = self.label(p, "", 10, MUTED, anchor="w", wraplength=680, justify="left")
        self.note.pack(fill="x", pady=(8, 0))

    def records(self):
        return self.data.setdefault("cards", {}).setdefault(self.active_language, {}).setdefault(self.topic.get(), {})

    def update_progress(self):
        lang = self.active_language
        stats = self.data.get("cards", {}).get(lang, {})
        reviewed = sum(len(entries) for entries in stats.values())
        best = self.data.get("scores", {}).get(lang, {}).get(self.topic.get())
        replies = self.data.get("ai_replies", {}).get(lang, 0)
        self.progress_label.configure(text=f"{reviewed} cards reviewed  ·  Best quiz: {str(best) + '/6' if best is not None else 'not taken'}  ·  {replies} AI replies")

    def reset_practice(self):
        cards = deck(self.active_language, self.topic.get())
        now = time.time()
        self.pile = arrange_deck(cards, self.records(), now)
        self.due_count = sum(self.records().get(en, {}).get("due", 0) <= now for en, _ in self.pile)
        self.card_index = 0
        self.update_progress()
        self.note.configure(text=NOTES.get(self.active_language, "Practice at your own pace. Cards you miss return sooner."))
        self.show_card()

    def clear_actions(self):
        for widget in self.actions.winfo_children():
            widget.destroy()

    def show_card(self):
        self.clear_actions()
        self.back.configure(text="")
        if not self.pile:
            self.card_tag.configure(text="AI TUTOR AVAILABLE")
            self.front.configure(text="No starter deck for this language")
            self.back.configure(text="Use the AI Tutor tab to practice with your model.")
        elif self.card_index >= len(self.pile):
            self.card_tag.configure(text="ROUND COMPLETE")
            self.front.configure(text="You finished the deck.")
            self.back.configure(text="Your ratings are saved on this computer.")
            self.button(self.actions, "Review again", self.reset_practice).pack(anchor="w")
        else:
            english, _ = self.pile[self.card_index]
            self.card_tag.configure(text=f"FLASHCARD  {self.card_index + 1} / {len(self.pile)}   ·   {self.due_count} DUE AT START")
            self.front.configure(text=english)
            self.button(self.actions, "Reveal translation", self.reveal_card, True).pack(anchor="w")

    def reveal_card(self):
        _, target = self.pile[self.card_index]
        self.back.configure(text=target)
        self.clear_actions()
        self.button(self.actions, "Practice again", lambda: self.rate(False)).pack(side="left")
        self.button(self.actions, "I knew it", lambda: self.rate(True), True).pack(side="left", padx=8)

    def rate(self, known):
        english, _ = self.pile[self.card_index]
        self.records()[english] = review_record(self.records().get(english, {}), known, time.time())
        self.save()
        self.update_progress()
        self.card_index += 1
        self.show_card()

    def start_quiz(self):
        self.quiz = deck(self.active_language, self.topic.get())
        if not self.quiz:
            return
        random.shuffle(self.quiz)
        self.q_index, self.q_score = 0, 0
        self.show_question()

    def show_question(self):
        self.clear_actions()
        self.back.configure(text="")
        if self.q_index == len(self.quiz):
            scores = self.data.setdefault("scores", {}).setdefault(self.active_language, {})
            scores[self.topic.get()] = max(self.q_score, scores.get(self.topic.get(), 0))
            self.save()
            self.update_progress()
            self.card_tag.configure(text="QUIZ COMPLETE")
            self.front.configure(text=f"{self.q_score} out of {len(self.quiz)} correct")
            self.back.configure(text="Your best score is saved on this computer.")
            self.button(self.actions, "Try again", self.start_quiz).pack(anchor="w")
            return
        en, answer = self.quiz[self.q_index]
        options = [answer, *random.sample([target for _, target in self.quiz if target != answer], 3)]
        random.shuffle(options)
        self.card_tag.configure(text=f"QUICK QUIZ  {self.q_index + 1} / {len(self.quiz)}")
        self.front.configure(text=en)
        for choice in options:
            self.button(self.actions, choice, lambda c=choice, a=answer: self.grade(c, a)).pack(fill="x", pady=2)

    def grade(self, choice, answer):
        correct = choice == answer
        self.q_score += int(correct)
        self.back.configure(text=("Correct: " if correct else "Not quite. Answer: ") + answer)
        self.clear_actions()
        self.button(self.actions, "Next", self.next_question, True).pack(anchor="w")

    def next_question(self):
        self.q_index += 1
        self.show_question()

    def build_connection(self):
        p = self.connect_panel
        self.label(p, "Connect your local model", 22, weight="bold").pack(anchor="w")
        self.label(p, "Choose a provider, start its server, then refresh and select a chat model.", 11, MUTED).pack(anchor="w", pady=(3, 12))
        fields = ttk.Frame(p)
        fields.pack(fill="x")
        fields.columnconfigure(1, weight=1)
        self.engine_box = self.combo(fields, self.engine, tuple(ENGINES), 25, self.switch_engine)
        self.model_box = self.combo(fields, self.model, (), 25, self.save, edit=True)
        for i, (name, widget) in enumerate((
            ("PROVIDER", self.engine_box),
            ("SERVER ADDRESS", ttk.Entry(fields, textvariable=self.endpoint)),
            ("CHAT MODEL", self.model_box),
            ("TOKEN (OPTIONAL)", ttk.Entry(fields, textvariable=self.token, show="*")),
        )):
            self.label(fields, name, 9, MUTED, weight="bold").grid(row=i, column=0, sticky="w", padx=(0, 15), pady=4)
            widget.grid(row=i, column=1, sticky="ew", pady=4)
        row = ttk.Frame(p)
        row.pack(fill="x", pady=10)
        self.scan_button = self.button(row, "Refresh models", self.scan_models, True)
        self.scan_button.pack(side="left")
        self.button(row, "Save settings", self.save_connection).pack(side="left", padx=8)
        self.conn_note = self.label(p, "", 11, MUTED, anchor="w", wraplength=680, justify="left")
        self.conn_note.pack(fill="x", pady=(0, 8))
        self.label(p, "LM Studio: open Developer → Start server.\nOllama: start the app or run ollama serve; install a chat model first.\nBy default both connect to this machine. Use a trusted private address for a LAN server.\nTokens are kept in memory only. Conversations aren’t saved to disk.", 10, MUTED, anchor="w", justify="left", wraplength=680).pack(fill="x")

    def load_engine(self, name):
        cfg = self.configs.get(name, {})
        self.endpoint.set(cfg.get("address", ENGINES[name][0]))
        self.model.set(cfg.get("model", ""))
        self.token.set(self.tokens.get(name, ""))
        self.model_box.configure(values=())
        self.update_badge("Not tested")
        self.conn_note.configure(text=f"Default address: {ENGINES[name][0]}", fg=MUTED)

    def save_engine(self, name):
        self.configs[name] = {"address": self.endpoint.get().strip(), "model": self.model.get().strip()}
        self.tokens[name] = self.token.get().strip()

    def switch_engine(self):
        self.save_engine(self.last_engine)
        self.last_engine = self.engine.get()
        self.load_engine(self.last_engine)
        self.save()

    def update_badge(self, status):
        self.link_status = status
        self.badge.configure(text=f"{self.engine.get()} · {status}")

    def save_connection(self):
        self.save()
        self.conn_note.configure(text="Address and model saved. The token stays in this session.", fg=GREEN)

    def current_server(self):
        return self.engine.get(), self.endpoint.get(), self.token.get()

    def scan_models(self):
        if self.busy:
            return
        args = self.current_server()
        self.save()
        self.conn_note.configure(text="Checking for models…", fg=MUTED)
        self.update_badge("Checking")
        def done(result, error):
            if error:
                self.conn_note.configure(text=error, fg=RED)
                self.update_badge("Unavailable")
                return
            if self.current_server() != args:
                self.conn_note.configure(text="The address or token changed. Refresh again.", fg=MUTED)
                self.update_badge("Not tested")
                return
            self.update_badge("Server reached")
            self.model_box.configure(values=result)
            if result and self.model.get() not in result:
                self.model.set(result[0])
            self.save()
            self.conn_note.configure(text=f"Found {len(result)} model(s). Choose a chat or instruct model." if result else "Server reached, but it returned no models. Install or make one available in the provider, then try again.", fg=GREEN if result else MUTED)
        self.run_job(lambda: models(*args), done)

    def run_job(self, work, callback):
        self.busy = True
        for widget in (self.engine_box, self.scan_button, self.send_button, self.start_button, self.clear_button):
            widget.state(["disabled"])
        def worker():
            try:
                self.jobs.put((callback, work(), None))
            except TutorError as exc:
                self.jobs.put((callback, None, str(exc)))
            except Exception:
                self.jobs.put((callback, None, "Unexpected model response. Verify the server and model in Connection."))
        threading.Thread(target=worker, daemon=True).start()

    def process_jobs(self):
        try:
            callback, result, error = self.jobs.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            for widget in (self.engine_box, self.scan_button, self.send_button, self.start_button, self.clear_button):
                widget.state(["!disabled"])
            callback(result, error)
        self.root.after(75, self.process_jobs)

    def save(self):
        self.save_engine(self.last_engine)
        self.data.update(language=self.active_language, level=self.level.get(), engine=self.engine.get())
        try:
            store_profile(self.path, self.data)
        except OSError:
            self.status.configure(text="Could not save progress. Check storage permissions.", fg=RED)

    def close(self):
        self.save()
        self.root.destroy()

def main():
    root = tk.Tk()
    LinguaLab(root)
    root.mainloop()

if __name__ == "__main__":
    main()
