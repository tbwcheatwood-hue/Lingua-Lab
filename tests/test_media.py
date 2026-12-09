"""Subtitles, clipping, playback errors and transcription fallbacks."""
from __future__ import annotations

import shutil
import subprocess
import types

import pytest

from engine import media
from engine.media import Cue, MediaError
from ui.media import MediaView

SRT = """1
00:00:01,000 --> 00:00:03,500
<i>Hola</i>, ¿cómo estás?

2
00:00:04,000 --> 00:00:06,000
Bien, gracias.
"""

VTT = """WEBVTT

00:00:01.000 --> 00:00:03.500
Hola, ¿cómo estás?

00:00:04.000 --> 00:00:06.000
Bien, gracias.
"""


def test_parse_srt_and_vtt():
    cues = media.parse_subtitles(SRT)
    assert len(cues) == 2
    assert cues[0].start == 1.0 and cues[0].end == 3.5
    assert cues[0].text == "Hola, ¿cómo estás?"
    assert cues[1].translation == ""
    assert media.parse_timestamp("01:02:03.250") == 3723.25
    assert len(media.parse_subtitles(VTT)) == 2


def test_bad_cues_are_skipped():
    text = "1\nnot a timestamp\nHello\n\n2\n00:00:02,000 --> 00:00:03,000\nOk\n"
    cues = media.parse_subtitles(text)
    assert [cue.text for cue in cues] == ["Ok"]
    with pytest.raises(MediaError):
        media.parse_timestamp("1:2:3")


def test_load_subtitles_and_translation_merge(tmp_path):
    path = tmp_path / "clip.srt"
    path.write_text(SRT, encoding="utf-8")
    cues = media.load_subtitles(path)
    translation = [Cue(1.0, 3.5, "Hello, how are you?"), Cue(4.0, 6.0, "Fine, thanks.")]
    merged = media.merge_translation(cues, translation)
    assert merged[0].translation == "Hello, how are you?"
    assert media.find_subtitle(path.with_suffix(".mp4")) == path
    empty = tmp_path / "empty.srt"
    empty.write_text("nothing", encoding="utf-8")
    with pytest.raises(MediaError):
        media.load_subtitles(empty)
    with pytest.raises(MediaError):
        media.load_subtitles(tmp_path / "absent.srt")


def test_load_cp932_japanese_subtitles(tmp_path):
    path = tmp_path / "japanese.srt"
    text = "1\n00:00:01,000 --> 00:00:03,000\nこんにちは、世界！\n"
    path.write_bytes(text.encode("cp932"))
    cues = media.load_subtitles(path)
    assert cues[0].text == "こんにちは、世界！"


def test_media_stop_terminates_and_waits_once(tmp_path):
    class Process:
        def __init__(self):
            self.terminated = False
            self.waited = 0

        def poll(self):
            return 0 if self.terminated else None

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.terminated = True

        def wait(self, timeout=None):
            self.waited += 1
            return 0

    view = object.__new__(MediaView)
    process = Process()
    view.process = process
    view.looping = True
    view.stop()
    assert process.terminated and process.waited == 1
    assert view.process is None and view.looping is False
    view.stop()


def test_clip_keeps_language_at_start(tmp_path, monkeypatch):
    import ui.media as media_ui

    monkeypatch.setattr(media_ui, "media_dir", lambda: tmp_path)
    monkeypatch.setattr(media_ui.media_engine, "clip_audio", lambda *args: tmp_path / "clip.wav")
    monkeypatch.setattr(media_ui.media_engine, "frame_image", lambda *args: tmp_path / "clip.png")

    class Info:
        def configure(self, **kwargs):
            pass

    class Listbox:
        def curselection(self):
            return (0,)

    class App:
        busy = False
        active_language = "Spanish (Latin America)"
        added = None

        def run_job(self, work, done, label=None):
            result = work()
            self.active_language = "Japanese"
            done(result, None)

        def add_card(self, front, back, **kwargs):
            self.added = (front, back, kwargs)
            return 1

    app = App()
    view = object.__new__(MediaView)
    view.app = app
    view.info = Info()
    view.listbox = Listbox()
    view.media_path = tmp_path / "clip.mp4"
    view.cues = [Cue(1.0, 2.0, "hola")]
    view.clip()
    assert app.added[2]["language"] == "Spanish (Latin America)"


def test_missing_ffmpeg_is_explained(tmp_path):
    with pytest.raises(MediaError) as error:
        media.clip_audio("clip.mp4", 0, 1, tmp_path / "out.wav", which=lambda name: None)
    assert "ffmpeg is not installed" in str(error.value)
    with pytest.raises(MediaError):
        media.frame_image("clip.mp4", 1, tmp_path / "f.png", which=lambda name: None)
    with pytest.raises(MediaError):
        media.play_segment("clip.mp4", 0, 1, which=lambda name: None)
    with pytest.raises(MediaError) as error:
        media.download_url("https://example.com/x", tmp_path, which=lambda name: None)
    assert "yt-dlp is not installed" in str(error.value)


def test_clip_audio_and_frame_with_real_ffmpeg(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    source = tmp_path / "tone.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-f", "lavfi",
            "-i", "color=c=blue:s=320x180:d=3", "-shortest", "-pix_fmt", "yuv420p", str(source),
        ],
        check=True,
    )
    audio = media.clip_audio(source, 0.5, 1.5, tmp_path / "line.wav")
    assert audio.stat().st_size > 1000
    frame = media.frame_image(source, 1.0, tmp_path / "frame.png")
    assert frame.stat().st_size > 50


def test_clip_failure_is_a_clean_message(tmp_path):
    def runner(command, **kwargs):
        raise subprocess.CalledProcessError(1, command, stderr=b"no such stream")

    with pytest.raises(MediaError) as error:
        media.clip_audio("x.mp4", 0, 1, tmp_path / "o.wav", which=lambda name: "/usr/bin/ffmpeg", runner=runner)
    assert "no such stream" in str(error.value)


def test_play_segment_uses_ffplay(tmp_path):
    seen = []

    def popen(command, **kwargs):
        seen.append(command)
        return types.SimpleNamespace(returncode=None)

    process = media.play_segment("clip.mp4", 2, 4, which=lambda name: "/usr/bin/ffplay", popen=popen)
    assert process.returncode is None
    assert seen[0][0] == "/usr/bin/ffplay" and "-ss" in seen[0] and "2.000" in seen[0]


def test_transcribe_media_with_a_fake_model(tmp_path):
    class Segment:
        def __init__(self, start, end, text):
            self.start, self.end, self.text = start, end, text

    class Model:
        def transcribe(self, path, language=None, vad_filter=False):
            return [Segment(0.0, 2.5, " Hola "), Segment(2.5, 4.0, "Adiós")], {}

    cues, error = media.transcribe_media(tmp_path / "x.wav", "es-419", loader=lambda *a, **k: Model())
    assert error == "" and len(cues) == 2
    assert cues[0].text == "Hola" and cues[0].end == 2.5


def test_transcribe_media_failure_and_missing_package(tmp_path):
    def broken(*args, **kwargs):
        raise RuntimeError("model missing")

    cues, error = media.transcribe_media(tmp_path / "x.wav", loader=broken)
    assert cues == [] and "model missing" in error
    cues, error = media.transcribe_media(tmp_path / "x.wav", loader=lambda *a, **k: type("M", (), {"transcribe": lambda *a, **k: ([], {})})())
    assert cues == [] and "No speech" in error
