"""Import the v0.1 ``LinguaLab/progress.json`` file once.

The import preserves schedules, best quiz scores, preferences and counters.
It does not create review events, so it never invents a history or a streak
from aggregate counts. The original file is copied to the backup directory and
left in place. The import is all-or-nothing and marked, so running it twice
changes nothing.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from core.decks import DeckCatalog
from core.paths import backups_dir, legacy_profile_path
from core.storage import Storage

MARKER_KEY = "legacy_import_v01"
LEGACY_SCHEDULER = "legacy-ladder"
MAX_BACKUP_NAME = 120


class LegacyError(ValueError):
    """The v0.1 profile cannot be imported."""


@dataclass
class LegacyReport:
    found: bool = False
    already_imported: bool = False
    imported_cards: int = 0
    skipped_cards: int = 0
    imported_scores: int = 0
    languages: list[str] = field(default_factory=list)
    backup: Path | None = None
    note: str = ""


def legacy_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def backup_original(path: Path, destination: Path | None = None, clock=time.time) -> Path:
    """Copy the v0.1 file to the backup directory, keeping the original."""
    folder = Path(destination) if destination else backups_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"progress-v0.1-{time.strftime('%Y%m%d-%H%M%S', time.localtime(clock()))}"
    target = folder / f"{stem}.json"
    counter = 1
    while target.exists():
        target = folder / f"{stem}-{counter}.json"
        counter += 1
    shutil.copy2(path, target)
    return target


def _card_index(catalog: DeckCatalog) -> dict[tuple[str, str, str], object]:
    index = {}
    for deck in catalog.decks:
        for topic in deck.topics:
            for card in topic.cards:
                index[(deck.name, topic.name, card.front)] = card
    return index


def import_v01(
    store: Storage,
    catalog: DeckCatalog,
    profile_path: Path | str | None = None,
    *,
    backup_directory: Path | str | None = None,
    clock=time.time,
) -> LegacyReport:
    """Import a v0.1 profile. Safe to call on every startup."""
    path = Path(profile_path) if profile_path else legacy_profile_path()
    marker = store.get_setting(MARKER_KEY)
    if isinstance(marker, dict):
        return LegacyReport(
            found=path.exists(),
            already_imported=True,
            imported_cards=int(marker.get("cards", 0)),
            skipped_cards=int(marker.get("skipped", 0)),
            imported_scores=int(marker.get("scores", 0)),
            languages=list(marker.get("languages", [])),
            backup=Path(marker["backup"]) if marker.get("backup") else None,
            note="The v0.1 profile was imported earlier.",
        )
    if not path.is_file():
        return LegacyReport(found=False)

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LegacyError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise LegacyError(f"{path} does not contain a JSON object.")
    cards_value = raw.get("cards")
    if cards_value is not None and not isinstance(cards_value, dict):
        raise LegacyError(f"{path} has a cards value that is not an object.")
    scores_value = raw.get("scores")
    if scores_value is not None and not isinstance(scores_value, dict):
        raise LegacyError(f"{path} has a scores value that is not an object.")

    index = _card_index(catalog)
    states: list[dict] = []
    skipped = 0
    languages: set[str] = set()
    for language, topics in (cards_value or {}).items():
        if not isinstance(topics, dict):
            skipped += 1
            continue
        for topic, entries in topics.items():
            if not isinstance(entries, dict):
                skipped += len(entries) if hasattr(entries, "__len__") else 1
                continue
            for front, record in entries.items():
                card = index.get((language, topic, front))
                if card is None or not isinstance(record, dict):
                    skipped += 1
                    continue
                step = _bounded_int(record.get("step"), 0, 7)
                due = _bounded_int(record.get("due"), 0)
                states.append(
                    {
                        "card_id": card.id,
                        "deck_id": card.deck_id,
                        "language": language,
                        "scheduler": LEGACY_SCHEDULER,
                        "state": {
                            "step": step,
                            "interval": float(2 ** (step - 1)) if step else 0.0,
                            "ease": 2.5,
                            "lapses": 0,
                            "reps": step,
                            "due": due,
                            "last_review": 0,
                            "stability": 0.0,
                            "difficulty": 0.0,
                            "raw": None,
                        },
                    }
                )
                languages.add(language)

    quizzes: list[tuple[str, str, int]] = []
    for language, topics in (scores_value or {}).items():
        if not isinstance(topics, dict):
            continue
        for topic, best in topics.items():
            if isinstance(best, int) and not isinstance(best, bool):
                quizzes.append((language, topic, max(0, min(6, best))))

    preferences: dict[str, object] = {}
    for key in ("language", "level", "engine"):
        value = raw.get(key)
        if isinstance(value, str) and 0 < len(value) <= 80:
            preferences[key] = value
    servers = raw.get("servers")
    if isinstance(servers, dict):
        providers = {}
        for name, config in servers.items():
            if not isinstance(name, str) or not isinstance(config, dict):
                continue
            entry = {}
            for field in ("address", "model"):
                value = config.get(field)
                if isinstance(value, str) and 0 < len(value) <= 240:
                    entry[field] = value
            if entry:
                providers[name] = entry
        if providers:
            preferences["providers"] = providers

    counters = {}
    replies = raw.get("ai_replies")
    if isinstance(replies, dict):
        for language, count in replies.items():
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                counters[f"ai_replies:{language}"] = count

    digest = legacy_digest(path)
    backup = backup_original(path, backup_directory, clock)
    marker_payload = {
        "sha256": digest,
        "imported_at": int(clock()),
        "backup": str(backup),
        "cards": len(states),
        "skipped": skipped,
        "scores": len(quizzes),
        "languages": sorted(languages),
        "source": str(path),
    }
    store.import_legacy(
        states=states,
        quizzes=quizzes,
        settings=preferences,
        counters=counters,
        marker_key=MARKER_KEY,
        marker=marker_payload,
    )
    return LegacyReport(
        found=True,
        imported_cards=len(states),
        skipped_cards=skipped,
        imported_scores=len(quizzes),
        languages=sorted(languages),
        backup=backup,
        note=f"Imported {len(states)} card schedules from the v0.1 profile.",
    )


def _bounded_int(value, minimum: int, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return minimum
    if maximum is not None:
        number = min(number, maximum)
    return max(minimum, number)
