"""Voice activity detection for the hands-free drill.

The live loop uses a small energy threshold over 16 kHz mono PCM, which needs
no package at all. ``silero-vad`` is used after the fact when it is installed,
to confirm that the clip contains speech. A missing or broken silero setup
never stops the drill: the energy result stands and the reason is reported.
"""
from __future__ import annotations

import math
import struct
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

FRAME_SECONDS = 0.03
DEFAULT_THRESHOLD = 550.0  # RMS over int16 samples; quiet rooms sit well below it


def pcm_from_wav(path: Path | str) -> tuple[bytes, int]:
    """Return (PCM bytes after the header, sample rate). Never raises."""
    path = Path(path)
    try:
        with wave.open(str(path), "rb") as source:
            return source.readframes(source.getnframes() or 0), source.getframerate()
    except (wave.Error, EOFError, OSError):
        pass
    try:
        raw = path.read_bytes()
    except OSError:
        return b"", 16000
    if raw.startswith(b"RIFF") and len(raw) > 44:
        return raw[44:], 16000
    return raw, 16000


def frames(pcm: bytes, frame_bytes: int):
    for index in range(0, len(pcm) - frame_bytes + 1, frame_bytes):
        yield pcm[index : index + frame_bytes]


def frame_rms(frame: bytes) -> float:
    if len(frame) < 2:
        return 0.0
    values = struct.unpack("<" + "h" * (len(frame) // 2), frame[: len(frame) // 2 * 2])
    return math.sqrt(sum(value * value for value in values) / max(len(values), 1))


def analyze_wav(path: Path | str, threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Measure speech time with the energy threshold."""
    pcm, rate = pcm_from_wav(path)
    frame_bytes = max(2, int(rate * FRAME_SECONDS) * 2)
    speech_frames = sum(1 for frame in frames(pcm, frame_bytes) if frame_rms(frame) >= threshold)
    total_frames = max(1, len(pcm) // frame_bytes)
    return {
        "duration": total_frames * FRAME_SECONDS,
        "speech_seconds": speech_frames * FRAME_SECONDS,
        "ratio": speech_frames / total_frames,
        "threshold": threshold,
        "rate": rate,
    }


def shape_wave(pcm: bytes, buckets: int = 220) -> list[float]:
    """Peak amplitude per bucket, scaled to 0..1, for a waveform drawing."""
    if not pcm or buckets < 2:
        return []
    size = max(2, len(pcm) // buckets)
    values = []
    for index in range(0, len(pcm), size):
        chunk = pcm[index : index + size]
        usable = len(chunk) // 2 * 2
        if not usable:
            break
        samples = struct.unpack("<" + "h" * (usable // 2), chunk[:usable])
        values.append(max(abs(sample) for sample in samples) / 32768.0)
        if len(values) >= buckets:
            break
    peak = max(values) or 1.0
    return [round(value / peak, 3) for value in values]


def shape_pitch(pcm: bytes, rate: int = 16000, buckets: int = 90) -> list[float]:
    """Zero-crossing pitch estimate per bucket, scaled to 0..1.

    A rough contour for a visual comparison, not a measured pitch track.
    """
    if not pcm or buckets < 2:
        return []
    size = max(2, len(pcm) // buckets)
    values = []
    for index in range(0, len(pcm), size):
        chunk = pcm[index : index + size]
        usable = len(chunk) // 2 * 2
        if usable < 4:
            break
        samples = struct.unpack("<" + "h" * (usable // 2), chunk[:usable])
        crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
        seconds = len(samples) / rate
        hz = crossings / (2 * seconds) if seconds else 0.0
        values.append(max(0.0, min(300.0, hz)))
        if len(values) >= buckets:
            break
    peak = max(values) or 1.0
    return [round(value / peak, 3) for value in values]


def wave_shapes(path: Path | str) -> dict:
    pcm, rate = pcm_from_wav(path)
    return {"wave": shape_wave(pcm), "pitch": shape_pitch(pcm, rate)}


def silero_speech_ratio(path: Path | str) -> tuple[float | None, str]:
    """Use silero-vad when available; return (ratio or None, note)."""
    try:
        from silero_vad import get_speech_timestamps, load_silero_vad, read_audio
    except Exception:  # noqa: BLE001 - optional package
        return None, "silero-vad is not installed; the energy threshold decides."
    try:
        model = load_silero_vad()
        audio = read_audio(str(path), sampling_rate=16000)
        stamps = get_speech_timestamps(audio, model, sampling_rate=16000)
        total = len(audio) / 16000 if len(audio) else 0
        spoken = sum((item["end"] - item["start"]) / 16000 for item in stamps)
        return (spoken / total if total else 0.0), "silero-vad confirmation."
    except Exception as exc:  # noqa: BLE001
        return None, f"silero-vad could not run ({exc}); the energy threshold decides."


class VadMonitor(threading.Thread):
    """Watch a growing WAV file and report when the speaker has finished."""

    def __init__(
        self,
        path: Path | str,
        on_done,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        start_seconds: float = 0.18,
        silence_seconds: float = 0.9,
        minimum_seconds: float = 0.3,
        timeout: float = 30.0,
    ) -> None:
        super().__init__(daemon=True, name="lingua-vad")
        self.path = Path(path)
        self.on_done = on_done
        self.threshold = threshold
        self.start_seconds = start_seconds
        self.silence_seconds = silence_seconds
        self.minimum_seconds = minimum_seconds
        self.timeout = timeout
        self._cancel_event = threading.Event()
        self.spoke = False
        self.heard_seconds = 0.0
        self.checked_seconds = 0.0

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        frame_bytes = int(16000 * FRAME_SECONDS) * 2
        voiced = 0.0
        quiet = 0.0
        started = False
        offset = 0
        began = time.monotonic()
        try:
            while not self._cancel_event.is_set():
                if time.monotonic() - began > self.timeout:
                    self._finish(False, "No answer was detected before the time limit.")
                    return
                try:
                    size = self.path.stat().st_size
                except OSError:
                    size = 0
                if offset == 0 and size >= 44:
                    offset = 44  # skip the WAV header, which grows as the file is written
                if size > offset:
                    raw = self.path.read_bytes()[offset:size]
                    offset = size
                    usable = len(raw) - (len(raw) % frame_bytes)
                    for index in range(0, usable, frame_bytes):
                        if self._cancel_event.is_set():
                            return
                        level = frame_rms(raw[index : index + frame_bytes])
                        if level >= self.threshold:
                            voiced += FRAME_SECONDS
                            quiet = 0.0
                            if not started and voiced >= self.start_seconds:
                                started = True
                                self.spoke = True
                        elif started:
                            quiet += FRAME_SECONDS
                            if quiet >= self.silence_seconds and voiced >= self.minimum_seconds:
                                self.heard_seconds = voiced
                                self._finish(True, "Speech finished.")
                                return
                    self.checked_seconds = voiced
                time.sleep(0.05)
        finally:
            if not self.spoke and not self._cancel_event.is_set():
                self._finish(False, "No speech was detected. Check the microphone.")

    def _finish(self, ok: bool, message: str) -> None:
        self._cancel_event.set()
        try:
            self.on_done(ok, message, self.heard_seconds)
        except Exception:  # noqa: BLE001 - a callback must not kill the thread
            pass


__all__ = [
    "DEFAULT_THRESHOLD",
    "FRAME_SECONDS",
    "VadMonitor",
    "analyze_wav",
    "pcm_from_wav",
    "shape_pitch",
    "shape_wave",
    "silero_speech_ratio",
    "wave_shapes",
]
