"""Word frequency lists and rank tiers.

A list is a text file with one word per line (most frequent first), a JSON list,
or ``{"language": "es", "words": [...]}``. Files are named by the target
language code: ``es.txt``, ``fr.json``, and so on. Nothing is bundled or
downloaded; without a list a word is simply unranked.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.dictionary import fold_key, word_key

TIERS = ((1_000, "Top 1k"), (5_000, "Top 5k"), (10_000, "Top 10k"))
MAX_WORDS = 200_000


def tier_for(rank: int | None) -> str:
    if rank is None:
        return "Unranked"
    for limit, name in TIERS:
        if rank <= limit:
            return name
    return "Rare"


class FrequencyList:
    def __init__(self, language: str, words: list[str], source: str = "") -> None:
        self.language = language
        self.source = source
        self.rank_by_word: dict[str, int] = {}
        for word in words[:MAX_WORDS]:
            key = word_key(word)
            if key and key not in self.rank_by_word:
                self.rank_by_word[key] = len(self.rank_by_word) + 1

    @property
    def size(self) -> int:
        return len(self.rank_by_word)

    def rank(self, word: str) -> int | None:
        key = word_key(word)
        if key in self.rank_by_word:
            return self.rank_by_word[key]
        return self.rank_by_word.get(fold_key(key))

    def tier(self, word: str) -> str:
        return tier_for(self.rank(word))

    def sorted_by_rank(self, words) -> list[str]:
        return sorted(words, key=lambda word: (self.rank(word) is None, self.rank(word) or 0, word))


class FrequencyIndex:
    """Frequency lists by language code, loaded once from a directory."""

    def __init__(self, directory: Path | str | None = None, lists=()) -> None:
        self.directory = Path(directory) if directory else None
        self.lists: dict[str, FrequencyList] = {item.language: item for item in lists}
        self.errors: list[str] = []
        self._loaded = False

    def load(self) -> "FrequencyIndex":
        if self._loaded:
            return self
        self._loaded = True
        if not self.directory or not self.directory.is_dir():
            return self
        for path in sorted(self.directory.iterdir()):
            if path.suffix.lower() not in (".txt", ".json"):
                continue
            try:
                self.lists.setdefault(path.stem, _read_list(path))
            except Exception as exc:  # noqa: BLE001 - one list must not stop the rest
                self.errors.append(f"{path.name}: {exc}")
        return self

    def for_language(self, locale: str | None) -> FrequencyList | None:
        self.load()
        if not locale:
            return None
        code = (locale or "").split("-")[0].lower()
        return self.lists.get(locale) or self.lists.get(code) or self.lists.get(locale.lower())

    def rank(self, locale: str | None, word: str) -> int | None:
        found = self.for_language(locale)
        return found.rank(word) if found else None

    def tier(self, locale: str | None, word: str) -> str:
        return tier_for(self.rank(locale, word))

    def badge(self, locale: str | None, word: str) -> str:
        rank = self.rank(locale, word)
        if rank is None:
            return "Frequency: unranked"
        return f"Frequency: {tier_for(rank)} (rank {rank})"

    def describe(self) -> str:
        self.load()
        if not self.lists:
            return "No frequency lists loaded. Add es.txt, fr.txt or a JSON list to the frequency folder."
        return "Frequency lists: " + ", ".join(f"{code} ({item.size})" for code, item in sorted(self.lists.items()))


def _read_list(path: Path) -> FrequencyList:
    language = path.stem.lower()
    if path.suffix.lower() == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            language = str(raw.get("language") or language)
            words = raw.get("words") or raw.get("terms") or []
        else:
            words = raw
    else:
        words = path.read_text(encoding="utf-8", errors="replace").splitlines()
    cleaned = [" ".join(str(word).split()) for word in words if str(word).strip() and not str(word).startswith("#")]
    return FrequencyList(language, cleaned, source=path.name)


__all__ = ["FrequencyIndex", "FrequencyList", "TIERS", "tier_for"]
