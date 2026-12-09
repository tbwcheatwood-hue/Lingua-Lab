"""Speech with mocked engines: missing, slow, cancelled and failing operations."""
from __future__ import annotations

import io
import pathlib
import subprocess
import sys
import types

import pytest

from engine.speech import SpeechConfig, SpeechError, SpeechService

WAV = b"RIFF" + b"\x00" * 400


class FakeProcess:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.stderr = io.BytesIO(b"")
        self.terminated = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.returncode = -9


def which_for(*names):
    def which(name):
        return f"/usr/bin/{name}" if name in names else None

    return which


def writing_runner(calls, *, fail=None):
    def runner(command, **kwargs):
        calls.append((command, kwargs))
        if fail is not None:
            raise fail
        for index, part in enumerate(command):
            if part in ("--output_file", "-w") and index + 1 < len(command):
                pathlib.Path(command[index + 1]).write_bytes(WAV)
        return types.SimpleNamespace(returncode=0, stdout=b"hola", stderr=b"")
    return runner


def test_missing_engines_are_named(tmp_path):
    service = SpeechService(SpeechConfig(), cache_dir=tmp_path, which=lambda name: None)
    result = service.synthesize("hola", "es")
    assert not result.ok
    assert "Piper is not installed" in result.message
    assert "Kokoro is not installed" in result.message
    assert "No system voice" in result.message
    availability = service.availability()
    assert not availability.tts and not availability.stt and not availability.recorder


def test_piper_synthesis_cache_and_speed_keys(tmp_path):
    calls = []
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    config = SpeechConfig(tts_engine="piper", piper_model=str(model))
    service = SpeechService(
        config, cache_dir=tmp_path / "cache", which=which_for("piper"), runner=writing_runner(calls)
    )
    first = service.synthesize("Quiero un café", "es-419", 1.0)
    second = service.synthesize("Quiero un café", "es-419", 1.0)
    slow = service.synthesize("Quiero un café", "es-419", 0.75)
    assert first.ok and first.engine == "piper"
    assert second.cached
    assert slow.ok and slow.path != first.path
    assert len(calls) == 2
    assert "--length_scale" in calls[1][0]
    assert first.path.is_file() and slow.path.is_file()
    assert len(list(service.cache_dir.glob("*.wav"))) == 2


def test_synthesis_failure_is_reported(tmp_path):
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    error = subprocess.CalledProcessError(1, ["piper"], stderr=b"voice model not found")
    service = SpeechService(
        SpeechConfig(tts_engine="piper", piper_model=str(model)),
        cache_dir=tmp_path / "cache",
        which=which_for("piper"),
        runner=writing_runner([], fail=error),
    )
    result = service.synthesize("hola", "es")
    assert not result.ok
    assert "voice model not found" in result.message


def test_slow_synthesis_times_out_with_a_message(tmp_path):
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    slow = subprocess.TimeoutExpired(["piper"], 60)
    service = SpeechService(
        SpeechConfig(tts_engine="piper", piper_model=str(model)),
        cache_dir=tmp_path / "cache",
        which=which_for("piper"),
        runner=writing_runner([], fail=slow),
    )
    result = service.synthesize("hola", "es")
    assert not result.ok
    assert "Piper" in result.message


def test_cancelled_synthesis_discards_the_partial_file(tmp_path):
    import threading

    calls = []
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    service = SpeechService(
        SpeechConfig(tts_engine="piper", piper_model=str(model)),
        cache_dir=tmp_path / "cache",
        which=which_for("piper"),
        runner=writing_runner(calls),
    )
    cancel = threading.Event()
    cancel.set()
    result = service.synthesize("hola", "es", cancel=cancel)
    assert not result.ok and result.message == "Cancelled."
    assert not list((tmp_path / "cache").glob("*.wav"))
    assert calls == []


def test_cache_limit_evicts_oldest_files(tmp_path):
    calls = []
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"model")
    cache = tmp_path / "cache"
    config = SpeechConfig(tts_engine="piper", piper_model=str(model), cache_limit_mb=1)
    service = SpeechService(config, cache_dir=cache, which=which_for("piper"), runner=writing_runner(calls))
    for index in range(3):
        path = cache / f"old-{index}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"0" * 600_000)
        path.touch()
    service._enforce_limit()
    assert len(list(cache.glob("*.wav"))) == 1
    service.config = SpeechConfig(tts_engine="piper", piper_model=str(model), cache_limit_mb=0)
    service._enforce_limit()
    assert len(list(cache.glob("*.wav"))) == 1, "0 MB disables eviction instead of deleting everything"
    removed, freed = service.clear_cache()
    assert removed == 1 and freed >= 0 and not list(cache.glob("*.wav"))


def test_playback_start_stop_and_async(tmp_path):
    processes = []

    def popen(command, **kwargs):
        process = FakeProcess()
        processes.append((command, process))
        return process

    service = SpeechService(SpeechConfig(), cache_dir=tmp_path, which=which_for("paplay"), popen=popen)
    audio = tmp_path / "line.wav"
    audio.write_bytes(WAV)
    service.play(audio)
    assert service.speaking()
    service.stop()
    assert processes[0][1].terminated
    assert not service.speaking()

    done = []
    service.play_async(audio, done=lambda ok, error: done.append((ok, error)))
    import time

    deadline = time.time() + 5
    while not done and time.time() < deadline:
        time.sleep(0.02)
    assert done and done[0] == (True, None)


def test_playback_without_a_player_is_an_error(tmp_path):
    service = SpeechService(SpeechConfig(), cache_dir=tmp_path, which=lambda name: None)
    with pytest.raises(SpeechError):
        service.play(tmp_path / "x.wav")


def test_recorder_start_stop_and_empty_recording(tmp_path):
    created = []

    def popen(command, **kwargs):
        created.append(command)
        process = FakeProcess()
        process.returncode = None
        return process

    service = SpeechService(
        SpeechConfig(input_device="plughw:1,0"),
        cache_dir=tmp_path,
        which=which_for("arecord"),
        popen=popen,
    )
    path = service.start_recording()
    assert service.recording()
    assert "-D" in created[0] and "plughw:1,0" in created[0]
    with pytest.raises(SpeechError):
        service.stop_recording()
    assert not service.recording()
    assert not path.exists()

    service.start_recording()
    with pytest.raises(SpeechError):
        service.start_recording()
    service.cancel_recording()
    assert not service.recording()
    assert not list(tmp_path.glob("lingua-record-*.wav"))


def test_transcription_with_a_mock_model(tmp_path, monkeypatch):
    class Segment:
        text = " Quiero un café "

    class FakeModel:
        calls = []

        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            FakeModel.calls.append(kwargs)

        def transcribe(self, path, language=None, vad_filter=False):
            return [Segment()], {"language": language}

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    service = SpeechService(SpeechConfig(), cache_dir=tmp_path, which=lambda name: None)
    audio = tmp_path / "line.wav"
    audio.write_bytes(WAV)
    result = service.transcribe(audio, "es-419")
    assert result.ok and result.text == "Quiero un café"
    assert result.engine == "faster-whisper"
    assert FakeModel.calls[-1]["local_files_only"] is True


def test_transcription_failure_is_reported(tmp_path, monkeypatch):
    class FailingModel:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("model file is corrupt")

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = FailingModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    service = SpeechService(SpeechConfig(stt_model="tiny"), cache_dir=tmp_path, which=lambda name: None)
    audio = tmp_path / "line.wav"
    audio.write_bytes(WAV)
    result = service.transcribe(audio, "es")
    assert not result.ok
    assert "could not load" in result.message


def test_older_faster_whisper_cannot_silently_download(tmp_path, monkeypatch):
    class OldModel:
        def __init__(self, model_name, device="cpu", compute_type="int8"):
            raise AssertionError("a model name must not be opened without offline support")

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = OldModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    service = SpeechService(SpeechConfig(stt_model="tiny"), cache_dir=tmp_path, which=lambda name: None)
    audio = tmp_path / "line.wav"
    audio.write_bytes(WAV)
    result = service.transcribe(audio, "es")
    assert not result.ok
    assert "cannot prove" in result.message


def test_recorder_uses_platform_audio_input(tmp_path, monkeypatch):
    import engine.speech as speech_module

    service = SpeechService(
        SpeechConfig(input_device="2"), cache_dir=tmp_path, which=which_for("ffmpeg")
    )
    monkeypatch.setattr(speech_module.sys, "platform", "darwin")
    command, name = service.recorder_command(tmp_path / "a.wav")
    assert name == "ffmpeg"
    assert "avfoundation" in command and ":2" in command

    service.config.input_device = "Microphone"
    monkeypatch.setattr(speech_module.sys, "platform", "win32")
    command, _ = service.recorder_command(tmp_path / "b.wav")
    assert "dshow" in command and "audio=Microphone" in command

    service.config.input_device = ""
    command, _ = service.recorder_command(tmp_path / "c.wav")
    assert command is None


def test_transcription_without_an_engine_is_a_message(tmp_path):
    service = SpeechService(SpeechConfig(), cache_dir=tmp_path, which=lambda name: None)
    audio = tmp_path / "line.wav"
    audio.write_bytes(WAV)
    result = service.transcribe(audio, "es")
    assert not result.ok
    assert "faster-whisper is not installed" in result.message
    assert not service.transcribe(tmp_path / "missing.wav", "es").ok


def test_speech_settings_round_trip():
    config = SpeechConfig(tts_engine="piper", piper_model="/tmp/v.onnx", cache_limit_mb=5000)
    restored = SpeechConfig.from_settings(config.to_settings())
    assert restored.tts_engine == "piper"
    assert restored.cache_limit_mb == 2000, "the cache limit is clamped"
