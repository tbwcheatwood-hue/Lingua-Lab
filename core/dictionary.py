"""Offline dictionary packs: instant lookup with no model and no network.

Supported pack formats, all read-only:

* Yomitan-style term banks (``*.json``), a list of arrays or objects.
* A simple JSON word list (``{"language": "es", "words": [...]}`` or a list).
* StarDict (``*.ifo`` with ``*.idx`` and ``*.dict`` or ``*.dict.dz``).
* SQLite word tables (``*.db`` / ``*.sqlite``) with a word and a definition column.

A pack is never downloaded or executed. An unreadable pack is reported and the
remaining packs stay usable.
"""
from __future__ import annotations

import gzip
import json
import re
import sqlite3
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

MAX_PACK_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 2_000_000
MAX_DEFINITIONS = 6
MAX_DEFINITION = 600
PUNCTUATION = ".,;:!?¡¿\"'«»“”‘’()[]{}–—-·"


@dataclass(frozen=True)
class Entry:
    term: str
    definitions: tuple[str, ...]
    reading: str = ""
    grammar: str = ""
    language: str = ""
    source: str = ""

    def meaning(self, limit: int = 300) -> str:
        text = self.definitions[0] if self.definitions else ""
        return text[:limit]

    def display(self) -> str:
        parts = [f"{self.term}" + (f" ({self.reading})" if self.reading else "")]
        if self.grammar:
            parts.append(self.grammar)
        for index, definition in enumerate(self.definitions, start=1):
            prefix = "• " if len(self.definitions) > 1 else ""
            parts.append(f"{prefix}{definition}")
        if self.source:
            parts.append(f"Source: {self.source}")
        return "\n".join(parts)


def word_key(word: str) -> str:
    """Lowercase, single-spaced form used for dictionary lookup."""
    text = " ".join((word or "").split()).casefold()
    text = text.translate({ord(char): None for char in PUNCTUATION})
    return " ".join(text.split())


def fold_key(word: str) -> str:
    """Lookup key with accents removed, used only as a second try."""
    decomposed = unicodedata.normalize("NFD", word_key(word))
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _clean(text) -> str:
    if isinstance(text, dict):
        text = text.get("content") or text.get("text") or text.get("gloss") or ""
    if isinstance(text, (list, tuple)):
        text = "; ".join(_clean(item) for item in text)
    if not isinstance(text, str):
        text = str(text)
    return " ".join(text.replace("<br>", " ").replace("<br/>", " ").split())[:MAX_DEFINITION]


def _definitions(value) -> tuple[str, ...]:
    if value is None:
        return ()
    items = value if isinstance(value, (list, tuple)) else [value]
    cleaned = [clean for item in items if (clean := _clean(item))]
    return tuple(cleaned[:MAX_DEFINITIONS])


class DictionaryPack:
    name = ""

    def entries(self) -> dict[str, Entry]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class JsonPack(DictionaryPack):
    def __init__(self, path: Path) -> None:
        self.path = path
        self.name = path.name
        self.language = ""
        self._entries: dict[str, Entry] = {}

    def load(self) -> None:
        if self.path.stat().st_size > MAX_PACK_BYTES:
            raise ValueError(f"{self.path.name}: the pack is larger than {MAX_PACK_BYTES // (1024 * 1024)} MB")
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            self.language = str(raw.get("language") or "")
            items = raw.get("words") or raw.get("entries") or raw.get("terms") or []
            if not items:
                items = list(raw.values()) if all(isinstance(v, dict) for v in raw.values()) else []
        else:
            items = raw
        if not isinstance(items, list):
            raise ValueError(f"{self.path.name}: expected a list of terms")
        for item in items[:MAX_ENTRIES]:
            entry = self._parse(item)
            if entry is not None:
                self._entries.setdefault(word_key(entry.term), entry)

    def _parse(self, item) -> Entry | None:
        if isinstance(item, (list, tuple)):
            if not item or not isinstance(item[0], str):
                return None
            term = item[0]
            reading = item[1] if len(item) > 1 and isinstance(item[1], str) else ""
            glossary = item[5] if len(item) > 5 else item[2] if len(item) > 2 else ""
            return Entry(term=term, definitions=_definitions(glossary), reading=reading, language=self.language, source=self.name)
        if not isinstance(item, dict):
            return None
        term = item.get("term") or item.get("word") or item.get("headword")
        if not isinstance(term, str) or not term.strip():
            return None
        value = item.get("definitions") or item.get("definition") or item.get("meaning") or item.get("glossary") or item.get("gloss")
        grammar = item.get("grammar") or item.get("pos") or item.get("part_of_speech") or ""
        return Entry(
            term=term,
            definitions=_definitions(value),
            reading=str(item.get("reading") or item.get("kana") or ""),
            grammar=str(grammar)[:120],
            language=str(item.get("language") or self.language or ""),
            source=self.name,
        )

    def entries(self):
        return self._entries


class StarDictPack(DictionaryPack):
    def __init__(self, ifo: Path) -> None:
        self.path = ifo
        self.name = ifo.name
        self.language = ""
        self._index: dict[str, tuple[int, int]] = {}
        self._data = b""

    def load(self) -> None:
        ifo_text = self.path.read_text(encoding="utf-8", errors="replace")
        meta = {}
        for line in ifo_text.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                meta[key.strip()] = value.strip()
        if meta.get("version", "").startswith("3.0"):
            raise ValueError(f"{self.path.name}: StarDict 3.0 offsets are not supported; use a 2.4.2 pack")
        self.language = meta.get("bookname", "").split(" ")[0]
        idx_path = self.path.with_suffix(".idx")
        if not idx_path.is_file():
            raise ValueError(f"{self.path.name}: the .idx file is missing")
        data_path = self.path.with_suffix(".dict")
        if not data_path.is_file():
            dz_path = self.path.with_suffix(".dict.dz")
            if not dz_path.is_file():
                raise ValueError(f"{self.path.name}: the .dict or .dict.dz file is missing")
            if dz_path.stat().st_size > MAX_PACK_BYTES * 4:
                raise ValueError(f"{self.path.name}: the dictionary data is too large")
            with gzip.open(dz_path, "rb") as handle:
                self._data = handle.read(MAX_PACK_BYTES)
        else:
            if data_path.stat().st_size > MAX_PACK_BYTES:
                raise ValueError(f"{self.path.name}: the dictionary data is too large")
            self._data = data_path.read_bytes()
        raw = idx_path.read_bytes()
        offset = 0
        count = 0
        while offset < len(raw) and count < MAX_ENTRIES:
            end = raw.find(b"\x00", offset)
            if end < 0 or end + 9 > len(raw):
                break
            word = raw[offset:end].decode("utf-8", "replace")
            start, size = struct.unpack(">II", raw[end + 1 : end + 9])
            self._index.setdefault(word_key(word), (start, size))
            offset = end + 9
            count += 1

    def entries(self):
        return {}

    def lookup(self, word: str) -> Entry | None:
        found = self._index.get(word_key(word))
        if found is None:
            return None
        start, size = found
        chunk = self._data[start : start + size]
        if not chunk:
            return None
        text = chunk.split(b"\x00", 1)[0].decode("utf-8", "replace")
        lines = [_clean(line) for line in re.split(r"\n|\\\\n", text) if _clean(line)]
        if not lines:
            return None
        grammar = lines[0] if "[" in lines[0] else ""
        return Entry(
            term=word,
            definitions=tuple(lines[:MAX_DEFINITIONS]),
            grammar=grammar[:120],
            source=self.name,
        )

    def close(self) -> None:
        self._data = b""
        self._index.clear()


class SqlitePack(DictionaryPack):
    def __init__(self, path: Path) -> None:
        self.path = path
        self.name = path.name
        self.conn: sqlite3.Connection | None = None
        self.table = ""
        self.word_column = ""
        self.definition_columns: list[str] = []

    def load(self) -> None:
        self.conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        tables = [
            row[0]
            for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            if not row[0].startswith("sqlite_")
        ]
        preferred_words = ("word", "term", "headword", "expression")
        preferred_defs = ("definition", "gloss", "meaning", "defs", "translation")
        for table in tables:
            columns = [row[1].lower() for row in self.conn.execute(f'PRAGMA table_info("{table}")')]
            word_column = next((name for name in preferred_words if name in columns), None)
            if word_column is None:
                continue
            defs = [name for name in preferred_defs if name in columns]
            if not defs:
                continue
            self.table, self.word_column, self.definition_columns = table, word_column, defs
            return
        raise ValueError(f"{self.path.name}: no word/definition table was found")

    def entries(self):
        return {}

    def lookup(self, word):
        if self.conn is None:
            return None
        columns = ", ".join([self.word_column, *self.definition_columns])
        row = self.conn.execute(
            f'SELECT {columns} FROM "{self.table}" WHERE "{self.word_column}" = ? COLLATE NOCASE LIMIT 1',
            (word.strip(),),
        ).fetchone()
        if row is None:
            return None
        values = []
        for name in self.definition_columns:
            value = row[name]
            if isinstance(value, str) and value.strip().startswith("["):
                try:
                    values.extend(json.loads(value))
                except ValueError:
                    values.append(value)
            else:
                values.append(value)
        return Entry(term=str(row[self.word_column]), definitions=_definitions(values), source=self.name)

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None


class DictionaryIndex:
    """Every loaded pack, queried by normalised word, then by accent-free key."""

    def __init__(self, directory: Path | str | None = None, packs=()) -> None:
        self.directory = Path(directory) if directory else None
        self.packs: list[DictionaryPack] = list(packs)
        self.errors: list[str] = []
        self._folded: dict[str, Entry] = {}
        self._loaded = False

    def load(self) -> "DictionaryIndex":
        if self._loaded:
            return self
        self._loaded = True
        for pack in self.packs:
            if not getattr(pack, "loaded", True):
                pack.load()
        paths: list[Path] = []
        if self.directory and self.directory.is_dir():
            paths = sorted(
                path for path in self.directory.iterdir() if path.suffix.lower() in (".json", ".ifo", ".db", ".sqlite", ".sqlite3")
            )
        for path in paths:
            try:
                pack = _pack_for(path)
                pack.load()
                self.packs.append(pack)
            except Exception as exc:  # noqa: BLE001 - one bad pack must not stop the rest
                self.errors.append(f"{path.name}: {exc}")
        for pack in self.packs:
            try:
                for key, entry in pack.entries().items():
                    self._folded.setdefault(fold_key(key), entry)
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"{pack.name}: {exc}")
        return self

    @property
    def available(self) -> bool:
        self.load()
        return bool(self.packs)

    def lookup(self, word: str) -> Entry | None:
        self.load()
        key = word_key(word)
        if not key:
            return None
        for pack in self.packs:
            if isinstance(pack, (StarDictPack, SqlitePack)):
                found = pack.lookup(key)
                if found is not None:
                    return found
            else:
                found = pack.entries().get(key)
                if found is not None:
                    return found
        return self._folded.get(fold_key(key))

    def close(self) -> None:
        for pack in self.packs:
            pack.close()

    def describe(self) -> str:
        self.load()
        if not self.packs:
            return "No offline dictionary packs loaded. Add Yomitan/Wiktionary JSON, StarDict or SQLite packs to the dictionaries folder."
        text = f"{len(self.packs)} pack(s) loaded: " + ", ".join(pack.name for pack in self.packs[:4])
        if len(self.packs) > 4:
            text += f" and {len(self.packs) - 4} more"
        if self.errors:
            text += f". {len(self.errors)} pack(s) could not be read."
        return text


def _pack_for(path: Path) -> DictionaryPack:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return JsonPack(path)
    if suffix == ".ifo":
        return StarDictPack(path)
    if suffix in (".db", ".sqlite", ".sqlite3"):
        return SqlitePack(path)
    raise ValueError(f"{path.name}: unsupported dictionary format")


__all__ = [
    "DictionaryIndex",
    "DictionaryPack",
    "Entry",
    "JsonPack",
    "SqlitePack",
    "StarDictPack",
    "fold_key",
    "word_key",
]
