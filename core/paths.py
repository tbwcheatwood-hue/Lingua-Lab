"""Where Lingua Lab keeps its data, caches and backups.

Every path honours an explicit environment override so tests and the packaged
builds never touch the real profile.
"""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "LinguaLab"


def _home() -> Path:
    return Path.home()


def user_data_dir() -> Path:
    """OS user data directory for the app.

    Linux: ``$XDG_DATA_HOME/LinguaLab`` (default ``~/.local/share``).
    macOS: ``~/Library/Application Support/LinguaLab``.
    Windows: ``%LOCALAPPDATA%\\LinguaLab``.
    """
    override = os.environ.get("LINGUA_LAB_DATA_DIR")
    if override:
        return Path(override).expanduser()
    home = _home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif os.sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / APP_NAME


def user_cache_dir() -> Path:
    override = os.environ.get("LINGUA_LAB_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    home = _home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif os.sys.platform == "darwin":
        base = home / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")
    return base / APP_NAME


def dictionaries_dir() -> Path:
    """Offline dictionary packs: Yomitan/Wiktionary JSON, StarDict or SQLite."""
    override = os.environ.get("LINGUA_LAB_DICTIONARIES")
    return Path(override).expanduser() if override else user_data_dir() / "dictionaries"


def frequency_dir() -> Path:
    """Word frequency lists, one per language."""
    override = os.environ.get("LINGUA_LAB_FREQUENCY")
    return Path(override).expanduser() if override else user_data_dir() / "frequency"


def media_dir() -> Path:
    """Audio and frame clips extracted from local media."""
    override = os.environ.get("LINGUA_LAB_MEDIA")
    return Path(override).expanduser() if override else user_data_dir() / "media"


def legacy_profile_path() -> Path:
    """The v0.1 progress file."""
    return user_data_dir() / "progress.json"


# Kept for backwards compatibility with the v0.1 module-level helper.
def profile_path() -> Path:
    return legacy_profile_path()


def database_path() -> Path:
    return user_data_dir() / "lingua_lab.db"


def backups_dir() -> Path:
    return user_data_dir() / "backups"


def exports_dir() -> Path:
    return user_data_dir() / "exports"


def cache_dir() -> Path:
    """Root for generated audio and other disposable files."""
    return user_cache_dir()


def speech_cache_dir() -> Path:
    return cache_dir() / "speech"


def ensure_dir(path: Path, mode: int = 0o700) -> Path:
    """Create a private directory if it is missing."""
    path.mkdir(mode=mode, parents=True, exist_ok=True)
    return path
