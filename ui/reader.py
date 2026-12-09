"""LingQ-style immersion reader."""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.reader import (
    comprehension,
    decode_position,
    document_from_row,
    import_file,
    import_text,
    meter_text,
    tokenize,
)


class PasteDialog(tk.Toplevel):
    def __init__(self, app, on_saved) -> None:
        super().__init__(app.root)
        self.app = app
        self.on_saved = on_saved
        self.title("Paste a text")
        self.transient(app.root)
        self.geometry("640x480")
        self.configure(bg=app.palette.bg)
        kit = app.kit
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        kit.label(body, "Paste an article or story", 16, weight="bold").pack(anchor="w", pady=(0, 6))
        self.title_var = tk.StringVar(value="Pasted text")
        ttk.Entry(body, textvariable=self.title_var).pack(fill="x", pady=(0, 8))
        self.text = tk.Text(body, wrap="word", height=14, font=(kit.family, 11), padx=8, pady=8)
        self.text.pack(fill="both", expand=True)
        self.text.focus_set()
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        kit.button(row, "Save", self.save, True).pack(side="right")
        kit.button(row, "Cancel", self.destroy).pack(side="right", padx=6)

    def save(self) -> None:
        try:
            document = import_text(self.title_var.get(), self.text.get("1.0", "end-1c"), "text")
        except ValueError as exc:
            messagebox.showerror("Paste a text", str(exc), parent=self)
            return
        self.on_saved(document)
        self.destroy()


class ReaderView:
    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.rows: list[dict] = []
        self.document = None
        self.row: dict | None = None
        self.chapter_index = 0
        self._build()
        self.refresh_list()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "Immersion reader", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Import a .txt or .epub file, or paste an article. Every word is coloured by your known-word status. "
            "Double-click a word to look it up and change its status; the text keeps your place.",
            10,
            palette.muted,
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))

        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 8))
        kit.button(row, "Import file…", self.import_file, True).pack(side="left")
        kit.button(row, "Paste text…", self.paste).pack(side="left", padx=6)
        kit.button(row, "Refresh highlighting", self.refresh_text).pack(side="left")
        self.meter = kit.label(row, "", 10, palette.muted, anchor="w", wraplength=400, justify="left")
        self.meter.pack(side="left", padx=12)

        body = ttk.Frame(p)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, width=210)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        kit.label(left, "YOUR TEXTS", 9, palette.muted, weight="bold").pack(anchor="w", pady=(0, 4))
        self.listbox = tk.Listbox(left, height=15, exportselection=False, font=(kit.family, 10))
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", lambda _: self.open_selected())
        kit.button(left, "Delete", self.delete_selected).pack(fill="x", pady=(6, 0))

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        chapter_row = ttk.Frame(right)
        chapter_row.pack(fill="x", pady=(0, 4))
        self.chapter_var = tk.StringVar()
        self.chapter_box = kit.combo(chapter_row, self.chapter_var, (), 30, self.change_chapter)
        self.chapter_box.pack(side="left")
        self.open_note = kit.label(chapter_row, "", 9, palette.muted)
        self.open_note.pack(side="left", padx=10)
        self.text = tk.Text(
            right,
            wrap="word",
            font=(kit.family, 13),
            bg=palette.card,
            fg=palette.ink,
            padx=18,
            pady=14,
            relief="flat",
            highlightbackground=palette.border,
            highlightthickness=1,
            spacing1=2,
            spacing3=4,
        )
        self.text.pack(fill="both", expand=True)
        self.text.bind("<Double-Button-1>", lambda _: self.lookup_selection())
        self.text.bind("<KeyRelease>", lambda _: self.save_position())
        self.text.tag_configure("known", foreground=palette.muted)
        self.text.tag_configure("learning", foreground="#8a5a00", underline=True)
        self.text.tag_configure("unknown", foreground=palette.green, font=(kit.family, 13, "bold"))
        self.note = kit.label(p, "", 9, palette.muted, anchor="w", wraplength=720, justify="left")
        self.note.pack(fill="x", pady=(6, 0))

    # -- list --------------------------------------------------------------
    def refresh_list(self) -> None:
        self.rows = self.app.store.texts()
        self.listbox.delete(0, "end")
        for row in self.rows:
            mark = "EPUB" if row["kind"] == "epub" else "TEXT"
            self.listbox.insert("end", f"{row['title'][:34]}  ({mark})")

    def selected_row(self) -> dict | None:
        selection = self.listbox.curselection()
        if not selection:
            return None
        index = selection[0]
        return self.rows[index] if index < len(self.rows) else None

    def open_selected(self) -> None:
        row = self.selected_row()
        if row is not None:
            self.load(row)

    def load(self, row: dict, start: bool = True) -> None:
        self.row = row
        self.document = document_from_row(row)
        self.chapter_index, line = decode_position(row.get("position") or 0)
        self.chapter_index = min(self.chapter_index, len(self.document.chapters) - 1)
        titles = [chapter.title for chapter in self.document.chapters]
        self.chapter_box.configure(values=titles)
        self.chapter_var.set(titles[self.chapter_index] if titles else "")
        self.render()
        if line:
            self.text.see(f"{max(1, line)}.0")
        self.open_note.configure(text=f"{len(self.document.chapters)} part(s)")

    # -- content -----------------------------------------------------------
    def change_chapter(self) -> None:
        title = self.chapter_var.get()
        titles = [chapter.title for chapter in (self.document.chapters if self.document else ())]
        if title in titles:
            self.chapter_index = titles.index(title)
            self.render()
            self.save_position()

    def render(self) -> None:
        if self.document is None:
            self.note.configure(text="Choose a text, or import one.")
            return
        chapter = self.document.chapters[self.chapter_index]
        statuses = self.app.store.word_statuses(self.app.active_language)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        position = 0
        for token in tokenize(chapter.text):
            # The segment before the token keeps the original spacing.
            self.insert_plain(chapter.text[position : token.start])
            start = self.text.index("end-1c")
            self.text.insert("end", token.text)
            mode = statuses.get(token.key, "unknown")
            self.text.tag_add(mode, start, f"{start}+{len(token.text)}c")
            position = token.end
        self.insert_plain(chapter.text[position:])
        self.text.configure(state="normal")
        self.update_meter(chapter.text)
        self.note.configure(text="Double-click a word to look it up, or select text and press L.")

    def insert_plain(self, text: str) -> None:
        if text:
            self.text.insert("end", text)

    def update_meter(self, text: str) -> None:
        statuses = self.app.store.word_statuses(self.app.active_language)
        self.meter.configure(text=meter_text(comprehension(text, statuses)))

    def refresh_text(self) -> None:
        if self.row is None:
            return
        # A lookup can refresh after a 1.5 s delay. Save the visible line now,
        # so a mouse-scrolled view does not jump back to the old saved place.
        self.save_position()
        self.load(self.row)

    def lookup_selection(self) -> None:
        try:
            selected = self.text.get("sel.first", "sel.last").strip()
        except tk.TclError:
            selected = ""
        if not selected:
            self.note.configure(text="Select a word first, then press L or double-click it.")
            return
        self.app.lookup(selected)
        self.app.root.after(1500, self.refresh_text)

    # -- import ------------------------------------------------------------
    def import_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root,
            title="Import reading text",
            filetypes=[("Books and text", "*.txt *.epub *.md"), ("Text", "*.txt *.md"), ("EPUB", "*.epub")],
        )
        if not path:
            return
        try:
            document = import_file(path)
        except ValueError as exc:
            messagebox.showerror("Import text", str(exc), parent=self.app.root)
            return
        self.save_document(document)

    def paste(self) -> None:
        PasteDialog(self.app, self.save_document)

    def save_document(self, document) -> None:
        text_id = self.app.store.add_text(document.title, document.to_content(), document.kind)
        self.refresh_list()
        row = next((item for item in self.rows if item["id"] == text_id), None)
        if row is not None:
            for index, item in enumerate(self.rows):
                if item["id"] == text_id:
                    self.listbox.selection_clear(0, "end")
                    self.listbox.selection_set(index)
            self.load(row)
        self.note.configure(text=f"Imported {document.title}. {len(document.chapters)} part(s).")

    def delete_selected(self) -> None:
        row = self.selected_row()
        if row is None:
            return
        if not messagebox.askyesno("Delete text", f"Remove “{row['title']}” from the reader?", parent=self.app.root):
            return
        self.app.store.delete_text(row["id"])
        self.document = None
        self.row = None
        self.text.delete("1.0", "end")
        self.meter.configure(text="")
        self.chapter_box.configure(values=())
        self.refresh_list()

    def save_position(self) -> None:
        if self.row is None:
            return
        line = int(float(self.text.index("@0,0").split(".")[0]))
        # `@"0,0"` is the first visible line, which is where the reader left off.
        self.app.store.set_text_position(self.row["id"], self.position_value(self.chapter_index, line))
        self.row["position"] = self.position_value(self.chapter_index, line)

    def position_value(self, chapter: int, line: int) -> int:
        return max(0, int(chapter)) * 1_000_000 + max(0, int(line))

    def set_busy(self, busy: bool) -> None:
        pass


__all__ = ["PasteDialog", "ReaderView"]
