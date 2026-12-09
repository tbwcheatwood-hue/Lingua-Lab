"""Media and subtitle sentence mining."""
from __future__ import annotations

import re
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from core.paths import media_dir
from engine import media as media_engine
from ui.reader import import_text


class MediaView:
    def __init__(self, app, frame: ttk.Frame) -> None:
        self.app = app
        self.frame = frame
        self.media_path: Path | None = None
        self.subtitle_path: Path | None = None
        self.cues: list = []
        self.translation_cues: list = []
        self.process: subprocess.Popen | None = None
        self.looping = False
        self.preview_image = None
        self._build()

    def _build(self) -> None:
        p = self.frame
        kit = self.app.kit
        palette = self.app.palette
        kit.label(p, "Media and subtitles", 22, weight="bold").pack(anchor="w")
        kit.label(
            p,
            "Open a local video or audio file with .srt or .vtt subtitles, click a line, then clip its audio "
            "and frame into the Imported deck. URL import needs yt-dlp; ffmpeg is used only for clips.",
            10,
            palette.muted,
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(2, 8))

        row = ttk.Frame(p)
        row.pack(fill="x", pady=(0, 4))
        kit.button(row, "Open media…", self.open_media, True).pack(side="left")
        kit.button(row, "Load subtitles…", self.load_subtitles).pack(side="left", padx=6)
        kit.button(row, "Translation subtitles…", self.load_translation).pack(side="left")
        kit.button(row, "Import URL…", self.import_url).pack(side="left", padx=6)
        self.info = kit.label(p, "", 10, palette.muted, anchor="w", wraplength=720, justify="left")
        self.info.pack(fill="x", pady=(4, 6))

        body = ttk.Frame(p)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True)
        self.listbox = tk.Listbox(left, height=14, exportselection=False, font=(kit.family, 10))
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", lambda _: self.preview_cue())

        right = ttk.Frame(body, width=290)
        right.pack(side="left", fill="y", padx=(10, 0))
        right.pack_propagate(False)
        self.time = kit.label(right, "", 9, palette.muted, weight="bold")
        self.time.pack(anchor="w")
        self.native = kit.label(right, "", 13, palette.ink, weight="bold", wraplength=280, justify="left", anchor="w")
        self.native.pack(fill="x", pady=(2, 4))
        self.translation = kit.label(right, "", 11, palette.green, wraplength=280, justify="left", anchor="w")
        self.translation.pack(fill="x")
        self.preview = ttk.Label(right, text="Select a line to preview its frame.")
        self.preview.pack(fill="x", pady=8)

        controls = ttk.Frame(right)
        controls.pack(fill="x")
        kit.button(controls, "Play line", self.play_line, True).pack(fill="x")
        loop_row = ttk.Frame(right)
        loop_row.pack(fill="x", pady=(6, 0))
        kit.button(loop_row, "Loop line", self.loop_line).pack(side="left", fill="x", expand=True)
        kit.button(loop_row, "Stop", self.stop).pack(side="left", padx=(6, 0))
        kit.button(right, "Clip to deck", self.clip).pack(fill="x", pady=(6, 0))
        kit.button(right, "Preview frame", self.preview_frame).pack(fill="x", pady=(6, 0))
        kit.button(right, "Transcribe audio", self.transcribe).pack(fill="x", pady=(6, 0))
        kit.button(right, "Save transcript to Reader", self.save_transcript).pack(fill="x", pady=(6, 0))

    # -- loading -----------------------------------------------------------
    def open_media(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root,
            title="Open media",
            filetypes=[("Media", " ".join(f"*{suffix}" for suffix in media_engine.MEDIA_SUFFIXES)), ("All files", "*")],
        )
        if not path:
            return
        self.media_path = Path(path)
        subtitle = media_engine.find_subtitle(self.media_path)
        if subtitle is not None:
            self._load_subtitle_file(subtitle)
        else:
            self.cues = []
            self.refresh()
            self.info.configure(text=f"Opened {self.media_path.name}. No matching subtitle found; load one.")

    def _load_subtitle_file(self, path: Path) -> None:
        try:
            self.cues = media_engine.load_subtitles(path)
        except media_engine.MediaError as exc:
            messagebox.showerror("Subtitles", str(exc), parent=self.app.root)
            return
        self.subtitle_path = Path(path)
        if self.translation_cues:
            self.cues = media_engine.merge_translation(self.cues, self.translation_cues)
        self.refresh()
        self.info.configure(text=f"{self.subtitle_path.name}: {len(self.cues)} line(s).")

    def load_subtitles(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root, title="Open subtitles", filetypes=[("Subtitles", "*.srt *.vtt")]
        )
        if path:
            self._load_subtitle_file(Path(path))

    def load_translation(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.app.root, title="Open translation subtitles", filetypes=[("Subtitles", "*.srt *.vtt")]
        )
        if not path:
            return
        try:
            self.translation_cues = media_engine.load_subtitles(path)
        except media_engine.MediaError as exc:
            messagebox.showerror("Subtitles", str(exc), parent=self.app.root)
            return
        if self.cues:
            self.cues = media_engine.merge_translation(self.cues, self.translation_cues)
        self.refresh()
        self.info.configure(text=f"Translation subtitles from {Path(path).name}.")

    def import_url(self) -> None:
        url = simpledialog.askstring("Import from URL", "Video or audio URL (yt-dlp):", parent=self.app.root)
        if not url:
            return
        if self.app.busy:
            return
        folder = media_dir()
        self.info.configure(text="Downloading with yt-dlp…")

        def done(result, error):
            if error:
                self.info.configure(text=error)
                return
            self.media_path = result["media"]
            if result.get("subtitle"):
                self._load_subtitle_file(result["subtitle"])
            else:
                self.info.configure(text=f"Downloaded {self.media_path.name}. No subtitles were downloaded.")

        self.app.run_job(lambda: media_engine.download_url(url, folder), done, label="yt-dlp")

    def refresh(self) -> None:
        self.listbox.delete(0, "end")
        for index, cue in enumerate(self.cues):
            line = f"{index + 1:>3}  {cue.clock()}  {cue.text}"
            if cue.translation:
                line += f"   |   {cue.translation}"
            self.listbox.insert("end", line)

    def selected(self):
        selection = self.listbox.curselection()
        if not selection or selection[0] >= len(self.cues):
            return None
        return self.cues[selection[0]]

    def preview_cue(self) -> None:
        cue = self.selected()
        if cue is None:
            return
        self.time.configure(text=cue.clock())
        self.native.configure(text=cue.text)
        self.translation.configure(text=cue.translation or "(no translation subtitles loaded)")

    # -- playback ----------------------------------------------------------
    def play_line(self, loop: bool = False) -> None:
        cue = self.selected()
        if cue is None:
            self.info.configure(text="Select a subtitle line first.")
            return
        if self.media_path is None:
            self.info.configure(text="Open a media file first.")
            return
        self.stop()
        try:
            self.process = media_engine.play_segment(self.media_path, cue.start, cue.end)
        except media_engine.MediaError as exc:
            self.info.configure(text=str(exc))
            return
        self.looping = loop
        self.info.configure(text=("Looping: " if loop else "Playing: ") + cue.text)
        if loop:
            self.app.root.after(int(max(250, cue.duration * 1000)) + 120, self._loop_tick, cue)

    def _loop_tick(self, cue) -> None:
        if not self.looping or self.app.root is None:
            return
        try:
            self.process = media_engine.play_segment(self.media_path, cue.start, cue.end)
        except media_engine.MediaError as exc:
            self.looping = False
            self.info.configure(text=str(exc))
            return
        self.app.root.after(int(max(250, cue.duration * 1000)) + 120, self._loop_tick, cue)

    def loop_line(self) -> None:
        self.looping = False
        self.play_line(loop=True)

    def stop(self) -> None:
        self.looping = False
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
        except OSError:
            pass
        try:
            process.wait(timeout=1.0)
        except (subprocess.TimeoutExpired, OSError):
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=0.5)
            except (subprocess.TimeoutExpired, OSError):
                pass

    # -- preview and clipping ---------------------------------------------
    def preview_frame(self) -> None:
        cue = self.selected()
        if cue is None or self.media_path is None:
            self.info.configure(text="Select a line and open a media file first.")
            return
        self.extract_and_show(cue, save=False)

    def extract_and_show(self, cue, save: bool) -> None:
        if self.app.busy:
            return
        target = media_dir() / "preview.png"
        media = self.media_path
        at = cue.start + min(0.5, cue.duration / 2)

        def work():
            return media_engine.frame_image(media, at, target)

        def done(path, error):
            if error:
                self.info.configure(text=error)
                return
            try:
                self.preview_image = tk.PhotoImage(file=str(path))
                self.preview.configure(image=self.preview_image, text="")
            except tk.TclError:
                self.preview.configure(text=f"Frame saved to {path}.")
            self.info.configure(text="Frame captured." if not save else f"Frame saved: {path}")

        self.app.run_job(work, done, label="frame")

    def clip(self) -> None:
        cue = self.selected()
        if cue is None or self.media_path is None:
            self.info.configure(text="Select a line and open a media file first.")
            return
        if self.app.busy:
            return
        folder = media_dir()
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{self.media_path.stem}-{int(cue.start)}")[:60]
        audio_path = folder / f"{stem}.wav"
        image_path = folder / f"{stem}.png"
        media = self.media_path
        # Keep the deck that was active when the clip started, even if the
        # learner switches language while ffmpeg runs.
        language = self.app.active_language
        is_video = media.suffix.lower() not in (".mp3", ".wav", ".m4a", ".ogg", ".flac")

        def work():
            audio = media_engine.clip_audio(media, cue.start, cue.end, audio_path)
            image = None
            if is_video:
                try:
                    image = media_engine.frame_image(media, cue.start + min(0.5, cue.duration / 2), image_path)
                except media_engine.MediaError:
                    image = None
            return audio, image

        def done(payload, error):
            if error:
                self.info.configure(text=error)
                return
            audio, image = payload
            front = cue.translation or cue.text
            if not cue.translation:
                self.info.configure(
                    text="No translation subtitles are loaded, so the sentence is on both sides of the card."
                )
            added = self.app.add_card(
                front, cue.text, tag="media", audio=str(audio), image=str(image or ""), language=language
            )
            self.info.configure(
                text=(
                    f"Added to the Imported deck with audio{' and image' if image else ''}."
                    if added
                    else "That card is already in the deck; the clip was saved."
                )
            )

        self.app.run_job(work, done, label="clip")

    # -- transcription -----------------------------------------------------
    def transcribe(self) -> None:
        if self.media_path is None:
            self.info.configure(text="Open a media file first.")
            return
        if self.app.busy:
            return
        path, locale = self.media_path, self.app.locale()
        self.info.configure(text="Transcribing in the background…")

        def done(result, error):
            if error:
                self.info.configure(text=error)
                return
            cues, note = result
            if note:
                self.info.configure(text=note)
                return
            self.cues = cues
            self.subtitle_path = None
            self.refresh()
            self.info.configure(text=f"Transcribed {len(cues)} line(s) with faster-whisper. Select a line to clip it.")

        self.app.run_job(lambda: media_engine.transcribe_media(path, locale), done, label="transcribe")

    def save_transcript(self) -> None:
        if not self.cues:
            self.info.configure(text="There are no lines to save.")
            return
        title = simpledialog.askstring("Save transcript", "Title:", initialvalue=(self.media_path.stem if self.media_path else "Transcript"), parent=self.app.root)
        if not title:
            return
        lines = [f"[{cue.clock()}] {cue.text}" + (f"  |  {cue.translation}" if cue.translation else "") for cue in self.cues]
        document = import_text(title, "\n".join(lines), "transcript")
        text_id = self.app.store.add_text(document.title, document.to_content(), document.kind)
        self.app.reader_view.refresh_list()
        self.info.configure(text=f"Saved transcript “{document.title}” to the Reader ({text_id}).")

    def set_busy(self, busy: bool) -> None:
        pass


__all__ = ["MediaView"]
