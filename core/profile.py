"""The v0.1 JSON profile: reading, atomic writing and the legacy interval ladder.

The app no longer schedules with this module (see :mod:`core.scheduler`), but
the reader is kept because first startup imports an existing
``LinguaLab/progress.json``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from core.paths import profile_path

DEFAULT_STEP_LIMIT = 7
MISS_DELAY = 600


def read_profile(path: Path | str) -> dict[str, Any]:
    """Read a v0.1 profile. A missing or damaged file reads as empty."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def store_profile(path: Path | str, data: dict[str, Any]) -> None:
    """Write a v0.1 profile atomically with owner-only permissions."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


class Profile:
    """Small facade used by the window when no database is configured."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else profile_path()
        self.data = read_profile(self.path)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def save(self) -> None:
        store_profile(self.path, self.data)


def arrange_deck(cards, records, now):
    """Order cards so due cards come first, then by due date."""
    return sorted(
        cards,
        key=lambda pair: (
            records.get(pair[0], {}).get("due", 0) > now,
            records.get(pair[0], {}).get("due", 0),
        ),
    )


def review_record(record, known, now):
    """The v0.1 two-button interval ladder.

    Kept so an old profile's schedules still make sense and so the compatibility
    helper in :mod:`core.scheduler` can describe what v0.1 did.
    """
    streak = min(DEFAULT_STEP_LIMIT, record.get("step", 0) + 1) if known else 0
    delay = (2 ** (streak - 1) * 86400) if known else MISS_DELAY
    return {"step": streak, "due": int(now + delay)}
