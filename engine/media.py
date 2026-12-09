"""Local media: subtitles, looping playback, audio/video clipping and links.

ffmpeg, ffplay and yt-dlp are optional system tools. Every function reports a
missing tool with a clean message instead of raising an obscure error.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

MEDIA_SUFFIXES = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".mp3", ".wav", ".m4a", ".ogg", ".flac")
SUBTITLE_SUFFIXES = (".srt", ".vtt")
MAX_SUBTITLE_BYTES = 20 * 1024 * 1024
SUBTITLE_ENCODINGS = ("utf-8-sig", "cp932", "shift_jis", "euc-jp", "gb18030", "big5", "euc-kr")
TIMING = re.compile(
    r"(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
)


class MediaError(ValueError):
    pass


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    translation: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def clock(self) -> str:
        return f"{_stamp(self.start)} → {_stamp(self.end)}"


def _stamp(seconds: float) -> str:
    minutes, sec = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{sec:02d}"


def parse_timestamp(value: str) -> float:
    match = re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})(?:[.,](\d{1,3}))?", (value or "").strip())
    if not match:
        raise MediaError(f"bad subtitle timestamp: {value}")
    hours, minutes, seconds = int(match.group(1)), int(match.group(2)), int(match.group(3))
    milliseconds = int((match.group(4) or "0").ljust(3, "0"))
    if minutes > 59 or seconds > 59:
        raise MediaError(f"bad subtitle timestamp: {value}")
    return hours * 3600 + minutes * 60 + seconds + milliseconds / 1000


def _clean_cue(text: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{\\[^}]*\}", "", text)
    text = " ".join(html.unescape(text).split())
    return re.sub(r"\s+([,.;:!?])", r"\1", text)


def parse_subtitles(text: str) -> list[Cue]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        match = TIMING.search(lines[index])
        if not match:
            index += 1
            continue
        try:
            start = parse_timestamp(match.group("start"))
            end = parse_timestamp(match.group("end"))
        except MediaError:
            index += 1
            continue
        index += 1
        body = []
        while index < len(lines) and lines[index].strip():
            body.append(lines[index].strip())
            index += 1
        label = _clean_cue(" ".join(body))
        if label:
            cues.append(Cue(start, end, label))
        index += 1
    return cues


def _decode_subtitles(data: bytes) -> str:
    text = ""
    for encoding in SUBTITLE_ENCODINGS:
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("cp1252", errors="replace")
    # CP1252 replaces undecodable bytes with U+FFFD. A few are harmless; a
    # large share means the file is binary or uses an unsupported encoding.
    bad = text.count("\ufffd")
    if bad and bad > max(1, len(text) // 100):
        raise MediaError("The subtitle file is not valid text in a supported encoding.")
    return text


def load_subtitles(path: Path | str) -> list[Cue]:
    path = Path(path)
    if not path.is_file():
        raise MediaError(f"No subtitle file at {path}.")
    if path.stat().st_size > MAX_SUBTITLE_BYTES:
        raise MediaError("That subtitle file is larger than 20 MB.")
    text = _decode_subtitles(path.read_bytes())
    cues = parse_subtitles(text)
    if not cues:
        raise MediaError("No cues were found. Use a .srt or .vtt file.")
    return cues


def find_subtitle(media: Path | str) -> Path | None:
    media = Path(media)
    for suffix in SUBTITLE_SUFFIXES:
        candidate = media.with_suffix(suffix)
        if candidate.is_file():
            return candidate
    for suffix in SUBTITLE_SUFFIXES:
        for candidate in media.parent.glob(f"*{suffix}"):
            if candidate.stem.lower().startswith(media.stem.lower()):
                return candidate
    return None


def merge_translation(cues: list[Cue], other: list[Cue]) -> list[Cue]:
    merged = []
    for cue in cues:
        match = next((item for item in other if abs(item.start - cue.start) <= 0.6), None)
        merged.append(Cue(cue.start, cue.end, cue.text, match.text if match else ""))
    return merged


def ffmpeg_path(which=shutil.which) -> str | None:
    return which("ffmpeg")


def ffplay_path(which=shutil.which) -> str | None:
    return which("ffplay") or which("ffprobe") and None


def clip_audio(media: Path | str, start: float, end: float, out: Path | str, *, which=shutil.which, runner=subprocess.run) -> Path:
    binary = which("ffmpeg")
    if not binary:
        raise MediaError("ffmpeg is not installed, so audio cannot be clipped.")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        binary, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, start):.3f}", "-to", f"{max(0.0, end):.3f}",
        "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", str(out),
    ]
    try:
        runner(command, capture_output=True, timeout=120, check=True)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", "replace").strip()
        raise MediaError(f"ffmpeg could not clip that segment. {detail[:300]}") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError(f"ffmpeg could not run: {exc}") from None
    if not out.is_file() or out.stat().st_size < 100:
        raise MediaError("ffmpeg produced no audio for that segment.")
    return out


def frame_image(media: Path | str, at: float, out: Path | str, *, which=shutil.which, runner=subprocess.run) -> Path:
    binary = which("ffmpeg")
    if not binary:
        raise MediaError("ffmpeg is not installed, so a frame cannot be captured.")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        binary, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, at):.3f}", "-i", str(media), "-frames:v", "1", "-q:v", "3", str(out),
    ]
    try:
        runner(command, capture_output=True, timeout=120, check=True)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", "replace").strip()
        raise MediaError(f"ffmpeg could not capture a frame. {detail[:300]}") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError(f"ffmpeg could not run: {exc}") from None
    if not out.is_file() or out.stat().st_size < 50:
        raise MediaError("ffmpeg produced no frame image.")
    return out


def play_segment(media: Path | str, start: float, end: float, *, which=shutil.which, popen=subprocess.Popen):
    binary = which("ffplay")
    if not binary:
        raise MediaError("ffplay is not installed (install ffmpeg), so media cannot play here.")
    command = [
        binary, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}",
        "-t", f"{max(0.1, end - start):.3f}", str(media),
    ]
    try:
        return popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise MediaError(f"Playback could not start: {exc}") from None


def transcribe_media(path: Path | str, locale: str = "", model_size: str = "base", loader=None) -> tuple[list[Cue], str]:
    """Transcribe audio to time-synced cues with faster-whisper."""
    if loader is None:
        try:
            from faster_whisper import WhisperModel
        except Exception:  # noqa: BLE001 - optional package
            return [], "faster-whisper is not installed (pip install faster-whisper)."
        loader = WhisperModel
    try:
        model = loader(model_size or "base", device="cpu", compute_type="int8")
        segments, _info = model.transcribe(str(path), language=(locale or "").split("-")[0] or None, vad_filter=True)
        cues = [
            Cue(float(segment.start), float(segment.end), " ".join(str(segment.text).split()))
            for segment in segments
            if str(segment.text).strip()
        ]
    except Exception as exc:  # noqa: BLE001 - model loading can fail in many ways
        return [], f"Transcription failed: {exc}"
    if not cues:
        return [], "No speech was found in that file."
    return cues, ""


def download_url(url: str, directory: Path | str, *, which=shutil.which, runner=subprocess.run) -> dict:
    """Download media and any subtitles with yt-dlp when it is installed."""
    binary = which("yt-dlp")
    if not binary:
        raise MediaError("yt-dlp is not installed (pip install yt-dlp), so URL import is unavailable.")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    template = str(directory / "%(title).80s.%(ext)s")
    command = [
        binary, "--no-playlist", "--write-subs", "--write-auto-subs", "--sub-langs", "all",
        "--convert-subs", "srt", "-o", template, url,
    ]
    try:
        runner(command, capture_output=True, timeout=900, check=True)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", "replace").strip()
        raise MediaError(f"yt-dlp could not download that URL. {detail[:300]}") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise MediaError(f"yt-dlp could not run: {exc}") from None
    media = sorted(
        (item for item in directory.iterdir() if item.suffix.lower() in MEDIA_SUFFIXES),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    if not media:
        raise MediaError("yt-dlp finished but no media file was found.")
    chosen = media[0]
    subtitle = find_subtitle(chosen)
    return {"media": chosen, "subtitle": subtitle}


__all__ = [
    "Cue",
    "MEDIA_SUFFIXES",
    "MediaError",
    "SUBTITLE_SUFFIXES",
    "clip_audio",
    "download_url",
    "ffmpeg_path",
    "ffplay_path",
    "find_subtitle",
    "frame_image",
    "load_subtitles",
    "merge_translation",
    "parse_subtitles",
    "parse_timestamp",
    "play_segment",
    "transcribe_media",
]
