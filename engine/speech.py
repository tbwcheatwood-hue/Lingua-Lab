"""Optional local speech: text to speech and speech to text.

Nothing here downloads a model. Each engine is used only when the user has
installed it and pointed the app at a model, and every absence is reported with
an explanation the window can show. Partial audio files are written to the
cache directory under a key that includes phrase, locale, voice, speed and
engine version, so a changed model or speed never reuses old audio.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from core.paths import speech_cache_dir

MAX_PHRASE = 600
MAX_CACHE_MB = 2000
SYNTH_TIMEOUT = 60
TRANSCRIBE_TIMEOUT = 240
PLAY_TIMEOUT = 120

TTS_CHOICES = ("Auto", "Piper", "Kokoro", "System voice", "Off")
STT_CHOICES = ("Auto", "faster-whisper", "whisper.cpp", "Off")
TTS_VALUES = {"Auto": "auto", "Piper": "piper", "Kokoro": "kokoro", "System voice": "system", "Off": "none"}
STT_VALUES = {"Auto": "auto", "faster-whisper": "faster-whisper", "whisper.cpp": "whisper.cpp", "Off": "none"}

ESPEAK_VOICES = {
    "es": "es",
    "es-419": "es-la",
    "fr": "fr",
    "de": "de",
    "it": "it",
    "pt": "pt",
    "pt-BR": "pt-br",
    "ja": "ja",
    "ko": "ko",
    "zh": "cmn",
    "zh-CN": "cmn",
    "nl": "nl",
    "sv": "sv",
    "tr": "tr",
    "pl": "pl",
    "en": "en",
}


class SpeechError(RuntimeError):
    """A speech operation cannot run, with a message for the user."""


@dataclass
class SpeechConfig:
    tts_engine: str = "auto"  # auto | piper | kokoro | system | none
    piper_model: str = ""
    piper_voice: str = ""
    kokoro_voice: str = "af_heart"
    stt_engine: str = "auto"  # auto | faster-whisper | whisper.cpp | none
    stt_model: str = ""
    whisper_binary: str = "whisper-cli"
    cache_limit_mb: int = 200
    input_device: str = ""

    def to_settings(self) -> dict:
        return asdict(self)

    @classmethod
    def from_settings(cls, values: dict | None) -> SpeechConfig:
        values = values or {}
        known = {key: values[key] for key in cls().__dict__ if key in values}
        config = cls(**known)
        config.cache_limit_mb = max(0, min(MAX_CACHE_MB, int(config.cache_limit_mb or 0)))
        return config


@dataclass
class TTSResult:
    ok: bool
    path: Path | None = None
    engine: str = ""
    message: str = ""
    cached: bool = False


@dataclass
class STTResult:
    ok: bool
    text: str = ""
    engine: str = ""
    message: str = ""
    duration: float = 0.0


@dataclass
class Availability:
    tts: bool
    tts_engine: str
    tts_detail: str
    playback: bool
    playback_detail: str
    stt: bool
    stt_engine: str
    stt_detail: str
    recorder: bool
    recorder_detail: str
    cache_mb: float = 0.0


def _version(module: str, fallback: str = "") -> str:
    try:
        return importlib.metadata.version(module)
    except Exception:  # noqa: BLE001 - not installed or no metadata
        return fallback


@contextmanager
def _offline_huggingface():
    """Make Hugging Face lookups cache-only, then restore the process state."""
    try:
        from huggingface_hub import constants as hf_constants
    except ImportError:
        raise SpeechError(
            "This engine needs huggingface_hub and cached model files; automatic downloads are disabled."
        ) from None
    old_constant = getattr(hf_constants, "HF_HUB_OFFLINE", False)
    old_env = os.environ.get("HF_HUB_OFFLINE")
    hf_constants.HF_HUB_OFFLINE = True
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        yield
    finally:
        hf_constants.HF_HUB_OFFLINE = old_constant
        if old_env is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = old_env


class _Backend:
    name = ""

    def available(self) -> bool:
        raise NotImplementedError

    def detail(self) -> str:
        return ""

    def version(self) -> str:
        return ""

    def synthesize(self, text: str, locale: str, speed: float, out: Path, timeout: float) -> None:
        raise NotImplementedError


class PiperBackend(_Backend):
    name = "piper"

    def __init__(self, which, runner, model: str) -> None:
        self.which = which
        self.runner = runner
        self.model = Path(model).expanduser() if model else None

    def available(self) -> bool:
        return bool(self.which("piper") and self.model and self.model.is_file())

    def detail(self) -> str:
        if not self.which("piper"):
            return "Piper is not installed (pip install piper-tts)."
        if not self.model:
            return "Choose a Piper voice model (.onnx) in Connection."
        if not self.model.is_file():
            return f"The Piper model was not found: {self.model}"
        return "Piper is ready."

    def version(self) -> str:
        if self.model:
            try:
                return f"{self.model.name}:{int(self.model.stat().st_size)}"
            except OSError:
                return self.model.name
        return ""

    def synthesize(self, text, locale, speed, out, timeout):
        cmd = [self.which("piper"), "--model", str(self.model), "--output_file", str(out)]
        if abs(speed - 1.0) > 0.01:
            cmd += ["--length_scale", f"{1.0 / speed:.3f}"]
        self._run(cmd, text, timeout)

    def _run(self, cmd, text, timeout):
        try:
            self.runner(
                cmd,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            message = (exc.stderr or b"").decode("utf-8", "replace").strip()
            raise SpeechError(f"Piper could not speak that text. {message[:200]}") from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise SpeechError(f"Piper could not run: {exc}") from None


class KokoroBackend(_Backend):
    name = "kokoro"

    def __init__(self, voice: str) -> None:
        self.voice = voice or "af_heart"
        self._pipeline = None
        self._language = None

    def _module(self):
        try:
            return importlib.import_module("kokoro")
        except Exception:  # noqa: BLE001
            return None

    def _cached(self) -> bool:
        """True only when the model and selected voice are already on disk."""
        try:
            from huggingface_hub import try_to_load_from_cache
        except ImportError:
            return False
        repo = "hexgrad/Kokoro-82M"
        for name in ("config.json", "kokoro-v1_0.pth", f"voices/{self.voice}.pt"):
            try:
                found = try_to_load_from_cache(repo_id=repo, filename=name)
            except Exception:  # noqa: BLE001 - cache backend differences
                return False
            if not isinstance(found, str):
                return False
        return True

    def available(self) -> bool:
        return self._module() is not None and self._cached()

    def detail(self) -> str:
        if self._module() is None:
            return "Kokoro is not installed (pip install kokoro)."
        if not self._cached():
            return "Kokoro is installed but its model and voice files are not cached; automatic downloads are disabled."
        return f"Kokoro is ready with voice {self.voice}."

    def version(self) -> str:
        return _version("kokoro", "kokoro")

    def synthesize(self, text, locale, speed, out, timeout):
        module = self._module()
        if module is None:
            raise SpeechError("Kokoro is not installed.")
        try:
            import numpy  # noqa: F401
            import soundfile
        except ImportError:
            raise SpeechError("Kokoro needs the numpy and soundfile packages for audio output.") from None
        try:
            language = (locale or "en").split("-")[0]
            # Kokoro loads weights and voice files from Hugging Face on first
            # use, including lazily on the call. Keep the whole operation
            # cache-only so a missing file is an error, not a download.
            with _offline_huggingface():
                if self._pipeline is None or self._language != language:
                    self._pipeline = module.KPipeline(lang_code=language)
                    self._language = language
                chunks = []
                for _gs, _ps, audio in self._pipeline(text, voice=self.voice, speed=speed):
                    chunks.append(audio)
            if not chunks:
                raise SpeechError("Kokoro returned no audio.")
            data = chunks[0] if len(chunks) == 1 else __import__("numpy").concatenate(chunks)
            soundfile.write(str(out), data, 24000)
        except SpeechError:
            raise
        except Exception as exc:  # noqa: BLE001 - model loading can fail in many ways
            raise SpeechError(
                "Kokoro needs its model and voice files cached locally. "
                f"Automatic downloads are disabled: {str(exc)[:160]}"
            ) from None


class SystemVoiceBackend(_Backend):
    name = "system"

    def __init__(self, which, runner) -> None:
        self.which = which
        self.runner = runner
        self.binary = which("espeak-ng") or which("espeak")

    def available(self) -> bool:
        return bool(self.binary)

    def detail(self) -> str:
        return "Using the system voice." if self.binary else "No system voice is installed (apt install espeak-ng)."

    def version(self) -> str:
        return Path(self.binary).name if self.binary else ""

    def synthesize(self, text, locale, speed, out, timeout):
        if not self.binary:
            raise SpeechError("No system voice is installed.")
        voice = ESPEAK_VOICES.get(locale, ESPEAK_VOICES.get((locale or "en").split("-")[0], "en"))
        rate = max(80, int(140 * max(0.25, min(2.0, speed))))
        cmd = [self.binary, "-w", str(out), "-v", voice, "-s", str(rate), text]
        try:
            self.runner(cmd, capture_output=True, timeout=timeout, check=True)
        except subprocess.CalledProcessError as exc:
            message = (exc.stderr or b"").decode("utf-8", "replace").strip()
            raise SpeechError(f"The system voice failed. {message[:200]}") from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise SpeechError(f"The system voice could not run: {exc}") from None


class SpeechService:
    """Synthesis, playback, recording and transcription for one window."""

    def __init__(
        self,
        config: SpeechConfig | None = None,
        cache_dir: Path | str | None = None,
        *,
        which=shutil.which,
        runner=subprocess.run,
        popen=subprocess.Popen,
    ) -> None:
        self.config = config or SpeechConfig()
        self.cache_dir = Path(cache_dir) if cache_dir else speech_cache_dir()
        self.which = which
        self.runner = runner
        self.popen = popen
        self._playback: subprocess.Popen | None = None
        self._play_lock = threading.Lock()
        self._recording = None

    # -- availability ------------------------------------------------------
    def tts_backend(self) -> tuple[_Backend | None, list[str]]:
        """Pick a backend and return (backend, reasons it is not ready)."""
        reasons: list[str] = []
        preference = (self.config.tts_engine or "auto").lower()
        if preference == "none":
            return None, ["Speech is turned off in Connection."]
        candidates = []
        if preference in ("auto", "piper"):
            candidates.append(PiperBackend(self.which, self.runner, self.config.piper_model))
        if preference in ("auto", "kokoro"):
            candidates.append(KokoroBackend(self.config.kokoro_voice))
        if preference in ("auto", "system"):
            candidates.append(SystemVoiceBackend(self.which, self.runner))
        for backend in candidates:
            if backend.available():
                return backend, reasons
            reasons.append(backend.detail())
        if not candidates:
            reasons.append(f"Unknown speech engine: {preference}")
        return None, reasons

    def playback_command(self) -> list[str] | None:
        for name, args in (
            ("paplay", []),
            ("aplay", ["-q"]),
            ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
        ):
            found = self.which(name)
            if found:
                return [found, *args]
        return None

    def recorder_command(self, path: Path) -> tuple[list[str] | None, str]:
        if sys.platform.startswith("linux") and self.which("arecord"):
            cmd = [self.which("arecord"), "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "wav"]
            if self.config.input_device:
                cmd += ["-D", self.config.input_device]
            return [*cmd, str(path)], "arecord"
        if self.which("ffmpeg"):
            cmd = [self.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y"]
            device = self.config.input_device.strip()
            if sys.platform == "darwin":
                # avfoundation uses :<audio-index>; :0 is the default device.
                cmd += ["-f", "avfoundation", "-i", f":{device or '0'}"]
            elif sys.platform.startswith("win"):
                if not device:
                    return None, "Set a DirectShow input device before recording on Windows."
                cmd += ["-f", "dshow", "-i", f"audio={device}"]
            else:
                cmd += ["-f", "pulse", "-i", device or "default"]
            return [*cmd, "-ac", "1", "-ar", "16000", str(path)], "ffmpeg"
        return None, ""

    def stt_backend(self) -> tuple[str | None, str]:
        preference = (self.config.stt_engine or "auto").lower()
        if preference == "none":
            return None, "Speech recognition is turned off in Connection."
        reasons = []
        if preference in ("auto", "faster-whisper"):
            try:
                importlib.import_module("faster_whisper")
            except Exception:  # noqa: BLE001
                reasons.append("faster-whisper is not installed (pip install faster-whisper).")
            else:
                return "faster-whisper", ""
        if preference in ("auto", "whisper.cpp"):
            binary = self.which(self.config.whisper_binary or "whisper-cli")
            if not binary:
                reasons.append("whisper.cpp is not installed (build whisper-cli and put it on PATH).")
            elif not self.config.stt_model:
                reasons.append("Choose a whisper.cpp model file in Connection.")
            elif not Path(self.config.stt_model).expanduser().is_file():
                reasons.append(f"The whisper.cpp model was not found: {self.config.stt_model}")
            else:
                return "whisper.cpp", ""
        return None, " ".join(reasons) or "No speech recognizer is available."

    def availability(self) -> Availability:
        backend, tts_reasons = self.tts_backend()
        playback = self.playback_command()
        stt, stt_reason = self.stt_backend()
        recorder_cmd, recorder_name = self.recorder_command(Path(tempfile.gettempdir()) / "lingua-probe.wav")
        return Availability(
            tts=backend is not None,
            tts_engine=backend.name if backend else "",
            tts_detail=backend.detail() if backend else " ".join(tts_reasons),
            playback=playback is not None,
            playback_detail="Audio playback is ready." if playback else "No audio player found (aplay, paplay or ffplay).",
            stt=stt is not None,
            stt_engine=stt or "",
            stt_detail=stt_reason,
            recorder=recorder_cmd is not None,
            recorder_detail=(
                f"Recording is ready through {recorder_name}. Press M to start and stop."
                if recorder_cmd
                else "No microphone recorder found for this platform."
            ),
            cache_mb=self.cache_size_mb(),
        )

    # -- cache -------------------------------------------------------------
    def cache_size_mb(self) -> float:
        total = 0
        if self.cache_dir.is_dir():
            for path in self.cache_dir.glob("*.wav"):
                try:
                    total += path.stat().st_size
                except OSError:
                    continue
        return round(total / (1024 * 1024), 1)

    def _cache_key(self, backend: _Backend, text: str, locale: str, speed: float) -> str:
        raw = "|".join(
            [backend.name, backend.version() or "0", locale or "", f"{speed:.2f}", text]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _enforce_limit(self) -> None:
        limit = max(0, self.config.cache_limit_mb) * 1024 * 1024
        if limit == 0 or not self.cache_dir.is_dir():
            return
        files = []
        total = 0
        for path in self.cache_dir.glob("*.wav"):
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append((stat.st_mtime, stat.st_size, path))
            total += stat.st_size
        if total <= limit:
            return
        for _mtime, size, path in sorted(files):
            if total <= limit:
                break
            try:
                path.unlink()
                total -= size
            except OSError:
                continue

    def clear_cache(self) -> tuple[int, int]:
        removed = 0
        freed = 0
        if self.cache_dir.is_dir():
            for path in self.cache_dir.glob("*.wav"):
                try:
                    freed += path.stat().st_size
                    path.unlink()
                    removed += 1
                except OSError:
                    continue
        return removed, freed

    # -- synthesis ---------------------------------------------------------
    def synthesize(self, text: str, locale: str, speed: float = 1.0, cancel: threading.Event | None = None) -> TTSResult:
        text = " ".join((text or "").split())[:MAX_PHRASE]
        if not text:
            return TTSResult(False, message="There is nothing to speak yet.")
        backend, reasons = self.tts_backend()
        if backend is None:
            return TTSResult(False, message="Speech is not available. " + " ".join(reasons))
        key = self._cache_key(backend, text, locale, speed)
        target = self.cache_dir / f"{key}.wav"
        if target.is_file() and target.stat().st_size > 44:
            return TTSResult(True, path=target, engine=backend.name, cached=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        partial = self.cache_dir / f"{key}.part.wav"
        if cancel is not None and cancel.is_set():
            return TTSResult(False, message="Cancelled.")
        try:
            backend.synthesize(text, locale, speed, partial, SYNTH_TIMEOUT)
        except SpeechError as exc:
            partial.unlink(missing_ok=True)
            return TTSResult(False, engine=backend.name, message=str(exc))
        if cancel is not None and cancel.is_set():
            partial.unlink(missing_ok=True)
            return TTSResult(False, message="Cancelled.")
        if not partial.is_file() or partial.stat().st_size <= 44:
            partial.unlink(missing_ok=True)
            return TTSResult(False, engine=backend.name, message="The speech engine produced no audio.")
        partial.replace(target)
        self._enforce_limit()
        return TTSResult(True, path=target, engine=backend.name)

    # -- playback ----------------------------------------------------------
    def play(self, path: Path | str) -> None:
        command = self.playback_command()
        if command is None:
            raise SpeechError("No audio player found (aplay, paplay or ffplay).")
        self.stop()
        try:
            process = self.popen([*command, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise SpeechError(f"Playback could not start: {exc}") from None
        with self._play_lock:
            self._playback = process

    def play_async(self, path, done=None) -> None:
        """Play without blocking; ``done(ok, error)`` runs on a worker thread."""
        try:
            self.play(path)
        except SpeechError as exc:
            if done:
                done(False, str(exc))
            return
        process = self._playback

        def waiter():
            try:
                process.wait(timeout=PLAY_TIMEOUT)
                ok = process.returncode in (0, None)
                error = None if ok else "Playback stopped with an error."
            except subprocess.TimeoutExpired:
                process.terminate()
                ok, error = False, "Playback took too long and was stopped."
            finally:
                with self._play_lock:
                    if self._playback is process:
                        self._playback = None
            if done:
                done(ok, error)

        threading.Thread(target=waiter, name="lingua-playback", daemon=True).start()

    def stop(self) -> None:
        with self._play_lock:
            process = self._playback
            self._playback = None
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def speaking(self) -> bool:
        with self._play_lock:
            return self._playback is not None and self._playback.poll() is None

    # -- recording ---------------------------------------------------------
    def start_recording(self) -> Path:
        if self._recording is not None:
            raise SpeechError("A recording is already running.")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(prefix="lingua-record-", suffix=".wav", dir=self.cache_dir, delete=False)
        path = Path(handle.name)
        handle.close()
        command, name = self.recorder_command(path)
        if command is None:
            path.unlink(missing_ok=True)
            raise SpeechError("No microphone recorder found for this platform.")
        try:
            process = self.popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise SpeechError(f"Recording could not start: {exc}") from None
        self._recording = {"process": process, "path": path, "name": name}
        return path

    def recording(self) -> bool:
        return self._recording is not None

    def stop_recording(self, discard: bool = False) -> Path | None:
        recording = self._recording
        self._recording = None
        if recording is None:
            return None
        process = recording["process"]
        path = recording["path"]
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
        except OSError:
            pass
        error = b""
        try:
            if process.stderr is not None:
                error = process.stderr.read() or b""
        except (OSError, ValueError):
            pass
        if discard:
            path.unlink(missing_ok=True)
            return None
        if not path.is_file() or path.stat().st_size < 1000:
            detail = error.decode("utf-8", "replace").strip().splitlines()
            path.unlink(missing_ok=True)
            raise SpeechError(
                "No audio was recorded. Check the microphone and its input device."
                + (f" {detail[-1][:200]}" if detail else "")
            )
        return path

    def cancel_recording(self) -> None:
        self.stop_recording(discard=True)

    # -- transcription -----------------------------------------------------
    def transcribe(self, path: Path | str, locale: str, cancel: threading.Event | None = None) -> STTResult:
        path = Path(path)
        if not path.is_file():
            return STTResult(False, message="The recording was not found.")
        backend, reason = self.stt_backend()
        if backend is None:
            return STTResult(False, message=reason)
        started = time.monotonic()
        try:
            if backend == "faster-whisper":
                text = self._faster_whisper(path, locale, cancel)
            else:
                text = self._whisper_cpp(path, locale, cancel)
        except SpeechError as exc:
            return STTResult(False, engine=backend, message=str(exc))
        if cancel is not None and cancel.is_set():
            return STTResult(False, engine=backend, message="Cancelled.")
        if not text.strip():
            return STTResult(False, engine=backend, message="The recognizer heard no speech.")
        return STTResult(True, text=text.strip(), engine=backend, duration=time.monotonic() - started)

    def _faster_whisper(self, path: Path, locale: str, cancel) -> str:
        try:
            from faster_whisper import WhisperModel
        except Exception:  # noqa: BLE001
            raise SpeechError("faster-whisper is not installed.") from None
        model_name = self.config.stt_model.strip() or "base"
        options = {"device": "cpu", "compute_type": "int8"}
        try:
            parameters = inspect.signature(WhisperModel).parameters
        except (TypeError, ValueError):
            parameters = {}
        supports_offline = "local_files_only" in parameters or any(
            item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values()
        )
        if supports_offline:
            options["local_files_only"] = True
        elif not Path(model_name).expanduser().is_dir():
            raise SpeechError(
                "This faster-whisper version cannot prove that a model name is local. "
                "Choose a local model folder instead; automatic downloads are disabled."
            )
        try:
            model = WhisperModel(model_name, **options)
        except Exception as exc:  # noqa: BLE001
            raise SpeechError(
                f"The speech model “{model_name}” could not load from local files: {exc}"
            ) from None
        language = (locale or "").split("-")[0] or None
        try:
            segments, _info = model.transcribe(str(path), language=language, vad_filter=True)
            parts = []
            for segment in segments:
                if cancel is not None and cancel.is_set():
                    break
                parts.append(segment.text)
        except Exception as exc:  # noqa: BLE001
            raise SpeechError(f"Transcription failed: {exc}") from None
        return " ".join(parts)

    def _whisper_cpp(self, path: Path, locale: str, cancel) -> str:
        binary = self.which(self.config.whisper_binary or "whisper-cli")
        if not binary:
            raise SpeechError("whisper.cpp is not installed.")
        model = Path(self.config.stt_model).expanduser()
        language = (locale or "").split("-")[0] or "auto"
        wav = path
        converted = None
        if self.which("ffmpeg"):
            converted = path.with_suffix(".16k.wav")
            try:
                self.runner(
                    [self.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                     "-ar", "16000", "-ac", "1", str(converted)],
                    capture_output=True,
                    timeout=60,
                    check=True,
                )
                wav = converted
            except (OSError, subprocess.SubprocessError):
                converted = None
        try:
            result = self.runner(
                [binary, "-m", str(model), "-f", str(wav), "-l", language, "-nt", "-np"],
                capture_output=True,
                timeout=TRANSCRIBE_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            raise SpeechError("Transcription took too long and was stopped.") from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise SpeechError(f"whisper.cpp could not run: {exc}") from None
        finally:
            if converted is not None:
                converted.unlink(missing_ok=True)
        if result.returncode != 0:
            detail = (result.stderr or b"").decode("utf-8", "replace").strip()
            raise SpeechError(f"whisper.cpp failed: {detail[:200]}")
        return (result.stdout or b"").decode("utf-8", "replace")


def speech_settings(store) -> SpeechConfig:
    return SpeechConfig.from_settings(store.get_setting("speech"))


def describe(config: SpeechConfig) -> str:
    return json.dumps(config.to_settings(), ensure_ascii=False)


__all__ = [
    "Availability",
    "SpeechConfig",
    "SpeechError",
    "SpeechService",
    "STT_CHOICES",
    "STT_VALUES",
    "STTResult",
    "TTS_CHOICES",
    "TTS_VALUES",
    "TTSResult",
    "describe",
    "speech_settings",
]
