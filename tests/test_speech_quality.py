"""Phoneme scoring and voice activity detection, with no audio hardware."""
from __future__ import annotations

import math
import struct
import time
import wave
import types

import pytest

from engine.pronounce import PhonemeScorer
from engine.vad import (
    DEFAULT_THRESHOLD,
    VadMonitor,
    analyze_wav,
    shape_pitch,
    shape_wave,
    silero_speech_ratio,
    wave_shapes,
)


def make_wav(path, parts, rate=16000):
    frames = []
    for amplitude, seconds in parts:
        count = int(rate * seconds)
        if amplitude == 0:
            frames.append(b"\x00\x00" * count)
        else:
            frames.append(
                b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 220 * index / rate))) for index in range(count))
            )
    with wave.open(str(path), "wb") as sink:
        sink.setnchannels(1)
        sink.setsampwidth(2)
        sink.setframerate(rate)
        sink.writeframes(b"".join(frames))
    return path


def fake_espeak(mapping):
    def runner(command, **kwargs):
        text = command[-1]
        return types.SimpleNamespace(returncode=0, stdout=mapping.get(text, "").encode("utf-8"), stderr=b"")
    return runner


def test_espeak_phonemes_are_aligned():
    scorer = PhonemeScorer(
        which=lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None,
        runner=fake_espeak({"hola": "ˈola", "ola": "ˈolo"}),
    )
    score = scorer.score("hola", "ola", "es")
    assert score.method == "espeak-ng IPA phonemes"
    assert score.total >= 3
    assert score.matched >= 1
    assert "phonemes matched" in score.message
    assert "not a pronunciation grade" in score.message
    assert score.target == "ˈola" and score.heard == "ˈolo"


def test_without_espeak_the_word_match_is_used():
    scorer = PhonemeScorer(which=lambda name: None)
    score = scorer.score("quiero un café", "quiero un cafe", "es")
    assert score.method.startswith("word match")
    assert score.ok is True
    assert "Install espeak-ng" in score.message


def test_no_speech_is_not_scored():
    scorer = PhonemeScorer(which=lambda name: None)
    score = scorer.score("hola", "   ")
    assert score.ok is False
    assert score.total == 0
    assert "nothing to compare" in score.message


def test_analyze_wav_finds_the_spoken_part(tmp_path):
    path = make_wav(tmp_path / "clip.wav", [(0, 0.5), (8000, 0.6), (0, 0.9)])
    result = analyze_wav(path)
    assert result["speech_seconds"] == pytest.approx(0.6, abs=0.1)
    assert 0.2 < result["ratio"] < 0.5
    assert result["threshold"] == DEFAULT_THRESHOLD


def test_wave_and_pitch_shapes_are_bounded(tmp_path):
    path = make_wav(tmp_path / "clip.wav", [(6000, 0.5), (0, 0.3)])
    shapes = wave_shapes(path)
    assert 0 < len(shapes["wave"]) <= 220
    assert 0 < len(shapes["pitch"]) <= 90
    assert all(0.0 <= value <= 1.0 for value in shapes["wave"])
    assert all(0.0 <= value <= 1.0 for value in shapes["pitch"])
    assert shape_wave(b"", 10) == [] and shape_pitch(b"", 16000, 10) == []


def test_vad_monitor_stops_after_silence(tmp_path):
    path = make_wav(tmp_path / "clip.wav", [(0, 0.4), (9000, 0.6), (0, 1.2)])
    seen = []
    monitor = VadMonitor(path, lambda ok, message, seconds: seen.append((ok, message, seconds)))
    monitor.start()
    monitor.join(timeout=5)
    assert seen and seen[0][0] is True
    assert seen[0][2] >= 0.3


def test_vad_monitor_times_out_without_speech(tmp_path):
    path = make_wav(tmp_path / "silent.wav", [(0, 2.0)])
    seen = []
    monitor = VadMonitor(path, lambda ok, message, seconds: seen.append((ok, message)), timeout=0.5)
    monitor.start()
    monitor.join(timeout=3)
    assert seen and seen[0][0] is False
    assert "No answer was detected" in seen[0][1]


def test_silero_missing_is_explained(tmp_path):
    pytest.importorskip  # keep the import explicit for readers
    path = make_wav(tmp_path / "clip.wav", [(1000, 0.2)])
    ratio, note = silero_speech_ratio(path)
    if ratio is None:
        assert "silero" in note.lower()
    else:
        assert 0.0 <= ratio <= 1.0
