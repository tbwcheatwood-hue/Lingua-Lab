"""Import, export and backup.

Imports are previewed first, then committed in one transaction. Archives and
embedded HTML are treated as untrusted: entries are never extracted to the
filesystem, sizes are capped, unsafe paths are rejected, and card templates and
scripts are never run.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from core.decks import Card, Deck, DeckCatalog
from core.storage import SCHEMA_VERSION, Storage, is_secret_key

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_CSV_ROWS = 50_000
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 5_000
MAX_ANKI_NOTES = 20_000
MAX_FIELD = 1_000
MAX_TAGS = 40
BACKUP_SCHEMA = 1
BACKUP_NAME = "lingua_lab.db"
MANIFEST_NAME = "manifest.json"
FRONT_NAMES = {"front", "english", "term", "prompt", "source"}
BACK_NAMES = {"back", "translation", "target", "answer", "definition"}


class ImportError(ValueError):
    """The file cannot be previewed or imported."""


class BackupError(ValueError):
    """A backup is missing, damaged or from a newer schema."""


@dataclass
class PreviewRow:
    line: int
    front: str
    back: str
    status: str  # ok | invalid | duplicate
    reason: str = ""
    tags: tuple[str, ...] = ()


@dataclass
class ImportPreview:
    kind: str
    path: Path
    rows: list[PreviewRow]
    columns: tuple[str, ...] = ()
    mapping: dict[str, str] = field(default_factory=dict)
    digest: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.rows)

    @property
    def invalid(self) -> int:
        return sum(1 for row in self.rows if row.status == "invalid")

    @property
    def duplicates(self) -> int:
        return sum(1 for row in self.rows if row.status == "duplicate")

    @property
    def valid(self) -> int:
        return sum(1 for row in self.rows if row.status == "ok")

    def importable(self, policy: str = "skip") -> list[PreviewRow]:
        if policy not in ("skip", "merge"):
            raise ValueError("policy must be 'skip' or 'merge'")
        if policy == "merge":
            return [row for row in self.rows if row.status in ("ok", "duplicate")]
        return [row for row in self.rows if row.status == "ok"]

    def summary(self) -> str:
        return (
            f"{self.total} rows: {self.valid} ready, {self.duplicates} duplicate, "
            f"{self.invalid} invalid"
        )


def _digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _normal(value: str) -> str:
    return " ".join(value.split()).casefold()


def _existing_pairs(existing) -> set[tuple[str, str]]:
    pairs = set()
    for item in existing or ():
        if isinstance(item, Card):
            pairs.add((_normal(item.front), _normal(item.back)))
        else:
            front, back = item
            pairs.add((_normal(front), _normal(back)))
    return pairs


def card_id_for(language: str, front: str, back: str) -> str:
    return "imp-" + hashlib.sha1(f"{language}\x1f{front}\x1f{back}".encode("utf-8")).hexdigest()[:16]


# ---- CSV -------------------------------------------------------------------


def read_csv_text(path: Path | str) -> str:
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_CSV_BYTES:
        raise ImportError(f"The CSV file is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB.")
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportError("The CSV file is not valid UTF-8, UTF-16 or Windows-1252 text.")


def csv_delimiter(text: str) -> str:
    sample = text[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        return ","


def csv_table(path: Path | str) -> tuple[list[str], list[list[str]], str]:
    """Return (header-or-empty, rows, delimiter)."""
    text = read_csv_text(path)
    delimiter = csv_delimiter(text)
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]
    if not rows:
        raise ImportError("The CSV file is empty.")
    header: list[str] = []
    if any(cell.strip().casefold() in FRONT_NAMES | BACK_NAMES for cell in rows[0]):
        header = [cell.strip() for cell in rows[0]]
        rows = rows[1:]
    return header, rows, delimiter


def guess_mapping(header: list[str], columns: int) -> dict[str, str]:
    """Map front and back to header names or to column indexes."""
    mapping: dict[str, str] = {}
    lowered = [name.casefold() for name in header]
    for field_name, names in (("front", FRONT_NAMES), ("back", BACK_NAMES)):
        for index, name in enumerate(lowered):
            if name in names:
                mapping[field_name] = header[index]
                break
    if not header:
        if columns < 2:
            raise ImportError("The CSV needs at least two columns: front and back.")
        mapping = {"front": "0", "back": "1"}
    if len(mapping) != 2:
        raise ImportError("Choose which column holds the front and which holds the back.")
    return mapping


def _csv_cell(row: list[str], column: str, header: list[str]) -> str:
    if column.isdigit():
        index = int(column)
        return row[index] if index < len(row) else ""
    try:
        index = [name.casefold() for name in header].index(column.casefold())
    except ValueError:
        return ""
    return row[index] if index < len(row) else ""


def preview_csv(path: Path | str, mapping: dict | None = None, existing=()) -> ImportPreview:
    path = Path(path)
    header, rows, _delimiter = csv_table(path)
    columns = tuple(header) if header else tuple(str(i) for i in range(max((len(r) for r in rows), default=0)))
    mapping = dict(mapping or guess_mapping(header, len(columns)))
    mapping = {str(key): str(value) for key, value in mapping.items()}
    if set(mapping) != {"front", "back"}:
        raise ImportError("The column mapping needs a front and a back column.")
    if len(rows) > MAX_CSV_ROWS:
        raise ImportError(f"The CSV has more than {MAX_CSV_ROWS} rows.")
    known = _existing_pairs(existing)
    seen: set[tuple[str, str]] = set()
    previews: list[PreviewRow] = []
    line = 1
    for row in rows:
        line += 1
        front = " ".join(_csv_cell(row, mapping["front"], header).split())
        back = " ".join(_csv_cell(row, mapping["back"], header).split())
        if not front or not back:
            previews.append(PreviewRow(line, front, back, "invalid", "front or back is empty"))
            continue
        if len(front) > MAX_FIELD or len(back) > MAX_FIELD:
            previews.append(PreviewRow(line, front[:80], back[:80], "invalid", "text is too long"))
            continue
        key = (_normal(front), _normal(back))
        if key in known:
            previews.append(PreviewRow(line, front, back, "duplicate", "already in this deck"))
        elif key in seen:
            previews.append(PreviewRow(line, front, back, "duplicate", "repeated in this file"))
        else:
            previews.append(PreviewRow(line, front, back, "ok"))
        seen.add(key)
    return ImportPreview(
        kind="csv",
        path=path,
        rows=previews,
        columns=columns,
        mapping=mapping,
        digest=_digest_file(path),
    )


# ---- Anki ------------------------------------------------------------------


class _TextExtractor(HTMLParser):
    """Keep text, drop every tag, never run anything."""

    SKIP = {"script", "style"}
    BREAK = {"br", "p", "div", "li", "tr", "td", "h1", "h2", "h3"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag in self.BREAK:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.BREAK:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def strip_html(value: str, limit: int = MAX_FIELD) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        text = " ".join("".join(parser.parts).split())
    except Exception:  # noqa: BLE001 - malformed HTML must not abort an import
        text = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())
    return text[:limit]


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or name.startswith("\\"):
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    parts = name.replace("\\", "/").split("/")
    return all(part not in ("..", "") for part in parts)


def _zstd_decompress(data: bytes) -> bytes:
    try:
        import zstandard
    except ImportError:
        raise ImportError(
            "This Anki export uses zstd compression. Install the optional zstandard "
            "package (python3 -m pip install .[anki]) or export with "
            "\"Support older Anki versions\" turned on."
        ) from None
    try:
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=MAX_ARCHIVE_BYTES)
    except Exception as exc:  # noqa: BLE001
        raise ImportError(f"The Anki collection could not be decompressed: {exc}") from None


def anki_notes(path: Path | str) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """Read notes from an .apkg without extracting it.

    Returns ``(notes, warnings)`` where each note is ``(front, back, tags)``.
    """
    path = Path(path)
    warnings: list[str] = []
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ImportError("The Anki archive is too large.")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ImportError(f"That file is not a valid Anki .apkg archive: {exc}") from None
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise ImportError("The Anki archive contains too many files.")
        for info in infos:
            if not _safe_member(info.filename):
                raise ImportError(f"The Anki archive contains an unsafe path: {info.filename!r}")
        total = sum(info.file_size for info in infos)
        if total > MAX_ARCHIVE_BYTES:
            raise ImportError("The Anki archive expands to an unsafe size.")
        names = {info.filename: info for info in infos}
        if any(name.isdigit() or name == "media" for name in names):
            warnings.append("media files in the Anki archive are not imported")
        entry = next(
            (name for name in ("collection.anki21b", "collection.anki21", "collection.anki2", "collection.anki") if name in names),
            None,
        )
        if entry is None:
            raise ImportError("This archive has no Anki collection. Export a deck from Anki as .apkg.")
        data = archive.read(entry)
    if not data.startswith(b"SQLite format 3\x00"):
        data = _zstd_decompress(data)
    if not data.startswith(b"SQLite format 3\x00"):
        raise ImportError("The Anki collection is not a SQLite database.")

    with tempfile.TemporaryDirectory(prefix="lingua-anki-") as folder:
        db_path = Path(folder) / "collection.anki2"
        db_path.write_bytes(data)
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
        except sqlite3.Error as exc:
            raise ImportError(f"The Anki collection cannot be read: {exc}") from None
        try:
            conn.row_factory = sqlite3.Row
            models = _anki_models(conn)
            rows = conn.execute("SELECT id, mid, flds, tags FROM notes ORDER BY id").fetchall()
            if len(rows) > MAX_ANKI_NOTES:
                raise ImportError(f"The archive has more than {MAX_ANKI_NOTES} notes.")
            notes = []
            for row in rows:
                fields = str(row["flds"] or "").split("\x1f")
                model = models.get(str(row["mid"]), {})
                field_names = [str(field.get("name") or "").casefold() for field in model.get("flds", [])]
                front_index = next((i for i, name in enumerate(field_names) if name in FRONT_NAMES), 0)
                back_index = next(
                    (i for i, name in enumerate(field_names) if i != front_index and name in BACK_NAMES),
                    1 if len(fields) > 1 else 0,
                )
                front = strip_html(fields[front_index]) if front_index < len(fields) else ""
                back = strip_html(fields[back_index]) if back_index < len(fields) else ""
                if not front or not back:
                    warnings.append(f"note {row['id']} has an empty front or back and was skipped")
                    continue
                tags = [tag for tag in str(row["tags"] or "").split() if 0 < len(tag) <= MAX_TAGS][:10]
                notes.append((front, back, tags))
        except sqlite3.Error as exc:
            raise ImportError(f"The Anki collection cannot be read: {exc}") from None
        finally:
            conn.close()
    if not notes:
        raise ImportError("No usable notes were found in the Anki archive.")
    return notes, warnings


def _anki_models(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT models FROM col LIMIT 1").fetchone()
    if row is None:
        raise ImportError("The Anki collection has no model table.")
    raw = row["models"]
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    try:
        models = json.loads(raw or "{}")
    except ValueError as exc:
        raise ImportError(f"The Anki models are not valid JSON: {exc}") from None
    if not isinstance(models, dict):
        raise ImportError("The Anki models are not a JSON object.")
    return models


def preview_apkg(path: Path | str, existing=()) -> ImportPreview:
    path = Path(path)
    notes, warnings = anki_notes(path)
    known = _existing_pairs(existing)
    seen: set[tuple[str, str]] = set()
    rows: list[PreviewRow] = []
    for index, (front, back, tags) in enumerate(notes):
        key = (_normal(front), _normal(back))
        if key in known:
            rows.append(PreviewRow(index + 1, front, back, "duplicate", "already in this deck", tuple(tags)))
        elif key in seen:
            rows.append(PreviewRow(index + 1, front, back, "duplicate", "repeated in this archive", tuple(tags)))
        else:
            rows.append(PreviewRow(index + 1, front, back, "ok", tags=tuple(tags)))
        seen.add(key)
    return ImportPreview(
        kind="apkg",
        path=path,
        rows=rows,
        columns=("front", "back"),
        mapping={"front": "first field", "back": "second field"},
        digest=_digest_file(path),
        warnings=warnings,
    )


# ---- committing an import --------------------------------------------------


@dataclass
class ImportResult:
    added: int
    skipped: int
    policy: str
    kind: str
    language: str
    topic: str


def commit_import(
    store: Storage,
    preview: ImportPreview,
    language: str,
    topic: str,
    *,
    policy: str = "skip",
    source: str | None = None,
    tags: list[str] | None = None,
) -> ImportResult:
    """Write the accepted rows in one transaction."""
    if policy not in ("skip", "merge"):
        raise ValueError("policy must be 'skip' or 'merge'")
    rows = preview.importable(policy)
    cards = [
        {
            "id": card_id_for(language, row.front, row.back),
            "front": row.front,
            "back": row.back,
            "accept": [],
            "tags": list(tags) if tags is not None else list(row.tags or ("imported",)),
        }
        for row in rows
    ]
    label = source or preview.path.name
    added, skipped = store.add_cards(
        cards,
        deck_id="imported",
        language=language,
        topic=topic,
        source=f"{preview.kind}:{label}"[:120],
        policy=policy,
        log=(preview.kind, label, preview.digest, policy),
    )
    return ImportResult(added, skipped, policy, preview.kind, language, topic)


# ---- exports ---------------------------------------------------------------


def deck_json(catalog: DeckCatalog, language: str, extra: list[Card] | None = None) -> dict:
    deck = catalog.deck(language)
    if deck is None:
        raise ValueError(f"Unknown deck: {language}")
    topics = [
        {
            "id": topic.id,
            "name": topic.name,
            "cards": [
                {
                    "id": card.id,
                    "front": card.front,
                    "back": card.back,
                    "accept": list(card.accept),
                    "tags": list(card.tags),
                    **({"cloze": card.cloze} if card.cloze else {}),
                    **({"audio": card.audio} if card.audio else {}),
                    **({"image": card.image} if card.image else {}),
                }
                for card in topic.cards
            ],
        }
        for topic in deck.topics
    ]
    if extra:
        topics.append(
            {
                "id": "imported",
                "name": "Imported",
                "cards": [
                    {
                        "id": card.id,
                        "front": card.front,
                        "back": card.back,
                        "accept": list(card.accept),
                        "tags": list(card.tags),
                        **({"cloze": card.cloze} if card.cloze else {}),
                        **({"audio": card.audio} if card.audio else {}),
                        **({"image": card.image} if card.image else {}),
                    }
                    for card in extra
                ],
            }
        )
    return {
        "schema_version": 1,
        "deck_id": deck.id,
        "name": deck.name,
        "source_language": deck.source_language,
        "target_language": deck.target_language,
        "target_locale": deck.target_locale,
        "notes": deck.notes,
        "topics": topics,
    }


def deck_csv(session, language: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["front", "back", "accept", "tags"])
    for topic in session.topics(language):
        for card in session.cards(language, topic):
            writer.writerow([card.front, card.back, "|".join(card.accept), " ".join(card.tags)])
    return buffer.getvalue()


def progress_json(store: Storage, catalog: DeckCatalog, language: str | None = None) -> dict:
    states = store.states(language=language) if language else store.states()
    limit = 20_000
    events = store.review_events(limit=limit, language=language)
    total = store.review_count(language)
    imported = {item["card_id"]: item for item in store.imported_cards()}
    cards = []
    for card_id, state in sorted(states.items()):
        card = catalog.card(card_id)
        extra = imported.get(card_id, {})
        cards.append(
            {
                "card_id": card_id,
                "deck_id": state["deck_id"],
                "language": state["language"],
                "front": card.front if card else extra.get("front", ""),
                "back": card.back if card else extra.get("back", ""),
                "due": state["due"],
                "due_iso": _iso(state["due"]),
                "interval": state["interval"],
                "reps": state["reps"],
                "lapses": state["lapses"],
                "scheduler": state["scheduler"],
                **({"audio": extra["audio"]} if extra.get("audio") else {}),
                **({"image": extra["image"]} if extra.get("image") else {}),
            }
        )
    word_status = {}
    for name in sorted({*catalog.languages(), *(state["language"] for state in states.values())}):
        statuses = store.word_statuses(name)
        if statuses:
            word_status[name] = statuses
    quizzes = [
        {"language": key[0], "topic": key[1], "best": value["best"], "attempts": value["attempts"]}
        for key, value in sorted(store.quiz_scores(language).items())
    ]
    settings = {key: value for key, value in store.settings().items() if not is_secret_key(key)}
    return {
        "schema_version": 1,
        "exported_at": int(time.time()),
        "language": language,
        "cards": cards,
        "quizzes": quizzes,
        "settings": settings,
        "word_status": word_status,
        "counters": store.legacy_counters(),
        "texts": store.texts(),
        "media": store.media_files(),
        "reviews_exported": len(events),
        "reviews_total": total,
        "reviews_truncated": total > len(events),
        "reviews": [
            {
                "card_id": event["card_id"],
                "rating": event["rating"],
                "reviewed_at": event["reviewed_at"],
                "reviewed_iso": _iso(event["reviewed_at"]),
                "local_day": event["local_day"],
                "scheduler": event["scheduler"],
            }
            for event in events
        ],
    }


def progress_csv(store: Storage, language: str | None = None) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["card_id", "language", "rating", "reviewed_at", "local_day", "interval", "next_due"])
    for event in store.review_events(limit=20_000, language=language):
        writer.writerow(
            [
                event["card_id"],
                event["language"],
                event["rating"],
                event["reviewed_at"],
                event["local_day"],
                event["interval"],
                event["next_due"],
            ]
        )
    return buffer.getvalue()


def write_text(path: Path | str, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _iso(timestamp: int) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(timestamp)))
    except (OverflowError, ValueError, OSError):
        return ""


# ---- backup and restore ----------------------------------------------------


def create_backup(store: Storage, catalog: DeckCatalog, destination_dir: Path | str, clock=time.time) -> Path:
    """Write a zip with a consistent database copy and a checksum manifest."""
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
    target = destination_dir / f"lingua-lab-backup-{stamp}.zip"
    counter = 1
    while target.exists():
        target = destination_dir / f"lingua-lab-backup-{stamp}-{counter}.zip"
        counter += 1
    with tempfile.TemporaryDirectory(prefix="lingua-backup-") as folder:
        db_copy = store.snapshot(Path(folder) / BACKUP_NAME)
        files = [
            {
                "name": BACKUP_NAME,
                "sha256": _digest_file(db_copy),
                "bytes": db_copy.stat().st_size,
            }
        ]
        manifest = {
            "schema_version": BACKUP_SCHEMA,
            "database_schema": SCHEMA_VERSION,
            "created_at": int(clock()),
            "created_iso": _iso(int(clock())),
            "decks": len(catalog.decks),
            "cards_learned": len(store.states()),
            "reviews": store.review_count(),
            "files": files,
        }
        partial = target.with_name(target.name + ".part")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
            archive.write(db_copy, BACKUP_NAME)
        try:
            os.chmod(partial, 0o600)
        except OSError:
            pass
        partial.replace(target)
    return target


@dataclass
class BackupInfo:
    path: Path
    manifest: dict
    size: int


def inspect_backup(path: Path | str) -> BackupInfo:
    path = Path(path)
    if not path.is_file():
        raise BackupError(f"No backup at {path}.")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise BackupError(f"{path.name} is not a valid backup archive: {exc}") from None
    with archive:
        for info in archive.infolist():
            if not _safe_member(info.filename):
                raise BackupError(f"The backup contains an unsafe path: {info.filename!r}")
        if MANIFEST_NAME not in archive.namelist():
            raise BackupError("The backup has no manifest.")
        try:
            manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
        except ValueError as exc:
            raise BackupError(f"The backup manifest is not valid JSON: {exc}") from None
        if manifest.get("schema_version") != BACKUP_SCHEMA:
            raise BackupError("This backup was made by an unsupported Lingua Lab version.")
        if int(manifest.get("database_schema", 0)) > SCHEMA_VERSION:
            raise BackupError("This backup needs a newer version of Lingua Lab.")
        files = manifest.get("files")
        if not isinstance(files, list) or not any(
            isinstance(item, dict) and item.get("name") == BACKUP_NAME for item in files
        ):
            raise BackupError("The backup manifest has no database file.")
        if BACKUP_NAME not in archive.namelist():
            raise BackupError("The backup archive has no database file.")
        for item in files:
            if not isinstance(item, dict):
                raise BackupError("The backup manifest has an invalid file entry.")
            name = item.get("name", "")
            if name not in archive.namelist():
                raise BackupError(f"The backup is missing {name}.")
            data = archive.read(name)
            if len(data) != int(item.get("bytes", -1)) or _digest_bytes(data) != item.get("sha256"):
                raise BackupError(f"{name} failed its checksum. The backup is damaged.")
    return BackupInfo(path=path, manifest=manifest, size=path.stat().st_size)


def restore_backup(path: Path | str, target_db: Path | str, clock=time.time) -> BackupInfo:
    """Verify a backup, then replace the database atomically.

    The current database is copied to a ``.pre-restore-<stamp>.db`` file first.
    """
    info = inspect_backup(path)
    target = Path(target_db)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(info.path) as archive:
        data = archive.read(BACKUP_NAME)
    # Stage next to the target. /tmp and the user data directory can be on
    # different filesystems, where os.replace() fails with EXDEV.
    staged = target.with_name(f"{target.name}.restore-{os.getpid()}.tmp")
    try:
        staged.write_bytes(data)
        try:
            os.chmod(staged, 0o600)
        except OSError:
            pass
        conn = sqlite3.connect(f"file:{staged}?mode=ro&immutable=1", uri=True)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise BackupError("The backup database failed its integrity check.")
            has_tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN ('card_state', 'review_events')"
            ).fetchone()[0]
            if has_tables != 2:
                raise BackupError("The backup database has no study tables.")
        finally:
            conn.close()
        if target.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
            shutil.copy2(target, target.with_name(f"{target.stem}.pre-restore-{stamp}{target.suffix}"))
        os.replace(staged, target)
    finally:
        if staged.exists():
            staged.unlink()
    return info


__all__ = [
    "BackupError",
    "BackupInfo",
    "ImportPreview",
    "ImportResult",
    "PreviewRow",
    "card_id_for",
    "commit_import",
    "create_backup",
    "csv_table",
    "deck_csv",
    "deck_json",
    "guess_mapping",
    "inspect_backup",
    "preview_apkg",
    "preview_csv",
    "progress_csv",
    "progress_json",
    "restore_backup",
    "strip_html",
    "write_text",
]
