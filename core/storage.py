"""SQLite storage for card state, review events, quizzes and settings.

All writes that belong together use one transaction: a review event and the
card state it produced are committed together, or not at all. Migrations are
also transactional and recorded, so running them twice is a no-op and a broken
migration leaves the previous schema intact.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA_VERSION = 2
WORD_STATUSES = ("unknown", "learning", "known")

BASE_SCHEMA = [
    """
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE card_state (
        card_id TEXT PRIMARY KEY,
        deck_id TEXT NOT NULL,
        language TEXT NOT NULL,
        step INTEGER NOT NULL DEFAULT 0,
        interval REAL NOT NULL DEFAULT 0,
        ease REAL NOT NULL DEFAULT 2.5,
        lapses INTEGER NOT NULL DEFAULT 0,
        reps INTEGER NOT NULL DEFAULT 0,
        due INTEGER NOT NULL DEFAULT 0,
        last_review INTEGER NOT NULL DEFAULT 0,
        stability REAL NOT NULL DEFAULT 0,
        difficulty REAL NOT NULL DEFAULT 0,
        raw TEXT,
        scheduler TEXT NOT NULL DEFAULT 'sm2',
        updated_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE review_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        card_id TEXT NOT NULL,
        deck_id TEXT NOT NULL,
        language TEXT NOT NULL,
        rating INTEGER NOT NULL,
        reviewed_at INTEGER NOT NULL,
        local_day TEXT NOT NULL,
        previous_due INTEGER NOT NULL DEFAULT 0,
        next_due INTEGER NOT NULL DEFAULT 0,
        interval REAL NOT NULL DEFAULT 0,
        elapsed REAL NOT NULL DEFAULT 0,
        scheduler TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'review'
    )
    """,
    "CREATE INDEX review_events_day ON review_events (local_day)",
    "CREATE INDEX review_events_card ON review_events (card_id)",
    "CREATE INDEX review_events_language ON review_events (language)",
    """
    CREATE TABLE quiz_scores (
        language TEXT NOT NULL,
        topic TEXT NOT NULL,
        best INTEGER NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (language, topic)
    )
    """,
    """
    CREATE TABLE imported_cards (
        card_id TEXT PRIMARY KEY,
        deck_id TEXT NOT NULL,
        language TEXT NOT NULL,
        topic TEXT NOT NULL,
        front TEXT NOT NULL,
        back TEXT NOT NULL,
        accept TEXT NOT NULL DEFAULT '[]',
        tags TEXT NOT NULL DEFAULT '[]',
        source TEXT NOT NULL DEFAULT 'import',
        created_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE import_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        source TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        imported_at INTEGER NOT NULL,
        added INTEGER NOT NULL,
        skipped INTEGER NOT NULL,
        policy TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE legacy_counters (
        name TEXT PRIMARY KEY,
        value INTEGER NOT NULL,
        imported_at INTEGER NOT NULL
    )
    """,
]

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (1, "initial schema", BASE_SCHEMA),
    (
        2,
        "known words, reading texts and media clips",
        [
            "ALTER TABLE imported_cards ADD COLUMN audio TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE imported_cards ADD COLUMN image TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE word_status (
                language TEXT NOT NULL,
                word TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'unknown',
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (language, word)
            )
            """,
            "CREATE INDEX word_status_status ON word_status (language, status)",
            """
            CREATE TABLE texts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'text',
                content TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE media (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL,
                title TEXT NOT NULL,
                subtitle_path TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
            """,
        ],
    ),
]

# Keys that must never be written to a backup or an export.
SECRET_HINTS = ("token", "secret", "password", "api_key", "apikey", "transcript", "conversation")


def local_day(timestamp: float | int) -> str:
    """The learner's local calendar day for a timestamp."""
    return datetime.fromtimestamp(int(timestamp)).strftime("%Y-%m-%d")


def timestamp_for(day: str) -> int:
    """Local midnight for a ``YYYY-MM-DD`` day, as a unix timestamp."""
    parsed = date.fromisoformat(day)
    return int(datetime(parsed.year, parsed.month, parsed.day).timestamp())


def is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(hint in lowered for hint in SECRET_HINTS)


class MigrationError(RuntimeError):
    pass


class Storage:
    """One SQLite database in the user data directory."""

    def __init__(self, path: Path | str, clock=time.time, migrations=None) -> None:
        self.path = Path(path)
        self.clock = clock
        self.migrations = list(MIGRATIONS if migrations is None else migrations)
        self._closed = False
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._registry_lock = threading.Lock()
        # SQLite allows one writer at a time. This lock keeps a transaction from
        # the window and one from the companion server from meeting at BEGIN.
        self._write_lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        if str(self.path) == ":memory:":
            self._memory_conn = self._connect()
        else:
            parent = self.path.parent
            created = not parent.exists()
            parent.mkdir(parents=True, exist_ok=True)
            if created:
                try:
                    os.chmod(parent, 0o700)
                except OSError:
                    pass
            # Set WAL once, before the companion server starts its threads.
            # A later journal_mode change would need a lock on an open database.
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()
        if str(self.path) != ":memory:":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    # -- connections -------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        """Open a connection for the calling thread.

        A connection holds the state of an open transaction. Sharing one
        between the window and the server would let one thread join the other
        thread's transaction, so each thread gets its own. WAL lets those
        connections read while one writes, and BEGIN IMMEDIATE waits on the
        busy timeout instead of failing at once.
        """
        if str(self.path) == ":memory:":
            conn = sqlite3.connect(":memory:", isolation_level=None, timeout=30, check_same_thread=False)
        else:
            conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        if str(self.path) != ":memory:":
            # synchronous is per connection; journal_mode is persistent.
            conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        """This thread's connection. Never share it with another thread."""
        if self._closed:
            raise sqlite3.ProgrammingError("Storage is closed")
        if self._memory_conn is not None:
            return self._memory_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
            with self._registry_lock:
                self._connections.append(conn)
        return conn

    # -- life cycle --------------------------------------------------------
    def close(self) -> None:
        self._closed = True
        with self._registry_lock:
            connections = [*self._connections]
            self._connections.clear()
        if self._memory_conn is not None:
            connections.append(self._memory_conn)
            self._memory_conn = None
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def __enter__(self) -> Storage:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        """One explicit transaction. Rolls back on any exception."""
        with self._write_lock:
            conn = self.conn
            cur = conn.cursor()
            cur.execute("BEGIN IMMEDIATE")
            try:
                yield cur
            except BaseException:
                conn.rollback()
                raise
            else:
                conn.commit()
            finally:
                cur.close()

    def migrate(self) -> int:
        """Apply every pending migration in its own transaction."""
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at INTEGER NOT NULL)"
        )
        applied = {row["version"] for row in self.conn.execute("SELECT version FROM schema_migrations")}
        for version, name, statements in self.migrations:
            if version in applied:
                continue
            try:
                with self.transaction() as cur:
                    for statement in statements:
                        cur.execute(statement)
                    cur.execute(
                        "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                        (version, name, int(self.clock())),
                    )
                    cur.execute(f"PRAGMA user_version = {int(version)}")
            except sqlite3.Error as exc:
                raise MigrationError(f"migration {version} ({name}) failed: {exc}") from exc
        self.version = max((version for version, _, _ in self.migrations), default=0)
        return self.version

    def schema_versions(self) -> list[dict]:
        return [
            {"version": row["version"], "name": row["name"], "applied_at": row["applied_at"]}
            for row in self.conn.execute("SELECT * FROM schema_migrations ORDER BY version")
        ]

    # -- settings ----------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        self.set_settings({key: value})

    def set_settings(self, values: dict[str, Any]) -> None:
        now = int(self.clock())
        with self.transaction() as cur:
            for key, value in values.items():
                if is_secret_key(key):
                    raise ValueError(f"refusing to store a secret setting: {key}")
                cur.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                    (key, json.dumps(value, ensure_ascii=False), now),
                )

    def settings(self) -> dict[str, Any]:
        return {row["key"]: json.loads(row["value"]) for row in self.conn.execute("SELECT key, value FROM settings")}

    # -- card state --------------------------------------------------------
    def card_state(self, card_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM card_state WHERE card_id = ?", (card_id,)).fetchone()
        return _state_row(row) if row else None

    def states(self, language: str | None = None, deck_id: str | None = None) -> dict[str, dict]:
        sql = "SELECT * FROM card_state"
        clauses, args = [], []
        if language:
            clauses.append("language = ?")
            args.append(language)
        if deck_id:
            clauses.append("deck_id = ?")
            args.append(deck_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        return {row["card_id"]: _state_row(row) for row in self.conn.execute(sql, args)}

    def save_state(self, card_id: str, deck_id: str, language: str, scheduler: str, state: dict) -> None:
        with self.transaction() as cur:
            _upsert_state(cur, card_id, deck_id, language, scheduler, state, int(self.clock()))

    def record_review(
        self,
        *,
        card_id: str,
        deck_id: str,
        language: str,
        rating: int,
        reviewed_at: float,
        scheduler: str,
        before: dict | None,
        after: dict,
        source: str = "review",
    ) -> int:
        """Commit one review event and its new card state together."""
        reviewed_at = int(reviewed_at)
        before = before or {}
        previous_due = int(before.get("due", 0))
        elapsed = max(0.0, reviewed_at - int(before.get("last_review", 0))) if before else 0.0
        with self.transaction() as cur:
            _upsert_state(cur, card_id, deck_id, language, scheduler, after, reviewed_at)
            cur.execute(
                "INSERT INTO review_events (card_id, deck_id, language, rating, reviewed_at, local_day,"
                " previous_due, next_due, interval, elapsed, scheduler, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    card_id,
                    deck_id,
                    language,
                    int(rating),
                    reviewed_at,
                    local_day(reviewed_at),
                    previous_due,
                    int(after.get("due", 0)),
                    float(after.get("interval", 0)),
                    elapsed,
                    scheduler,
                    source,
                ),
            )
            return cur.lastrowid

    def record_scheduled_review(
        self,
        *,
        card_id: str,
        deck_id: str,
        language: str,
        rating: int,
        reviewed_at: float,
        scheduler: str,
        schedule,
        source: str = "review",
    ) -> tuple[dict, int]:
        """Read, schedule and write one review inside one write transaction.

        The scheduling callback receives the current stored state. Holding the
        transaction across the read closes the desktop/phone race where two
        ratings both start from the same repetition count.
        """
        reviewed_at = int(reviewed_at)
        with self.transaction() as cur:
            row = cur.execute("SELECT * FROM card_state WHERE card_id = ?", (card_id,)).fetchone()
            before = _state_row(row) if row else {}
            after = schedule(before)
            previous_due = int(before.get("due", 0))
            elapsed = max(0.0, reviewed_at - int(before.get("last_review", 0))) if before else 0.0
            _upsert_state(cur, card_id, deck_id, language, scheduler, after, reviewed_at)
            cur.execute(
                "INSERT INTO review_events (card_id, deck_id, language, rating, reviewed_at, local_day,"
                " previous_due, next_due, interval, elapsed, scheduler, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    card_id,
                    deck_id,
                    language,
                    int(rating),
                    reviewed_at,
                    local_day(reviewed_at),
                    previous_due,
                    int(after.get("due", 0)),
                    float(after.get("interval", 0)),
                    elapsed,
                    scheduler,
                    source,
                ),
            )
            return after, cur.lastrowid

    def review_events(self, limit: int = 1000, language: str | None = None) -> list[dict]:
        sql = "SELECT * FROM review_events"
        args: list = []
        if language:
            sql += " WHERE language = ?"
            args.append(language)
        sql += " ORDER BY reviewed_at DESC, id DESC LIMIT ?"
        args.append(limit)
        rows = self.conn.execute(sql, args)
        return [dict(row) for row in rows]

    def events_for_card(self, card_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM review_events WHERE card_id = ? ORDER BY reviewed_at, id", (card_id,)
        )
        return [dict(row) for row in rows]

    def review_count(self, language: str | None = None) -> int:
        sql = "SELECT COUNT(*) FROM review_events"
        args: tuple = ()
        if language:
            sql += " WHERE language = ?"
            args = (language,)
        return self.conn.execute(sql, args).fetchone()[0]

    # -- known words -------------------------------------------------------
    def set_word_status(self, language: str, word: str, status: str) -> str:
        """Set a word to unknown, learning or known and return the stored value."""
        word = _word_key(word)
        if not word:
            raise ValueError("a word is required")
        if status not in WORD_STATUSES:
            raise ValueError(f"status must be one of {', '.join(WORD_STATUSES)}")
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO word_status (language, word, status, updated_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(language, word) DO UPDATE SET status = excluded.status,"
                " updated_at = excluded.updated_at",
                (language, word, status, int(self.clock())),
            )
        return status

    def word_status(self, language: str, word: str) -> str:
        row = self.conn.execute(
            "SELECT status FROM word_status WHERE language = ? AND word = ?", (language, _word_key(word))
        ).fetchone()
        return row["status"] if row else "unknown"

    def word_statuses(self, language: str) -> dict[str, str]:
        rows = self.conn.execute("SELECT word, status FROM word_status WHERE language = ?", (language,))
        return {row["word"]: row["status"] for row in rows}

    def known_count(self, language: str | None = None) -> int:
        sql = "SELECT COUNT(*) FROM word_status WHERE status = 'known'"
        args: tuple = ()
        if language:
            sql += " AND language = ?"
            args = (language,)
        return self.conn.execute(sql, args).fetchone()[0]

    def weakest_word_ids(self, language: str | None = None, limit: int = 10) -> list[str]:
        """Words marked learning first, then unknown words, for i+1 stories."""
        sql = "SELECT word FROM word_status"
        args: list = []
        if language:
            sql += " WHERE language = ?"
            args.append(language)
        sql += " ORDER BY CASE status WHEN 'learning' THEN 0 WHEN 'unknown' THEN 1 ELSE 2 END, word LIMIT ?"
        args.append(limit)
        return [row["word"] for row in self.conn.execute(sql, args)]

    # -- reader texts and media -------------------------------------------
    def add_text(self, title: str, content: str, kind: str = "text", position: int = 0) -> int:
        title = " ".join((title or "Untitled").split())[:120]
        now = int(self.clock())
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO texts (title, kind, content, position, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (title, kind, content, int(position), now, now),
            )
            return cur.lastrowid

    def texts(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM texts ORDER BY updated_at DESC, id DESC")]

    def text(self, text_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM texts WHERE id = ?", (int(text_id),)).fetchone()
        return dict(row) if row else None

    def set_text_position(self, text_id: int, position: int) -> None:
        with self.transaction() as cur:
            cur.execute(
                "UPDATE texts SET position = ?, updated_at = ? WHERE id = ?",
                (max(0, int(position)), int(self.clock()), int(text_id)),
            )

    def delete_text(self, text_id: int) -> None:
        with self.transaction() as cur:
            cur.execute("DELETE FROM texts WHERE id = ?", (int(text_id),))

    def add_media(self, path: str, title: str, subtitle_path: str = "") -> int:
        now = int(self.clock())
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO media (path, title, subtitle_path, created_at) VALUES (?, ?, ?, ?)",
                (str(path), title[:200], str(subtitle_path), now),
            )
            return cur.lastrowid

    def media_files(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM media ORDER BY created_at DESC, id DESC")]

    def set_media_position(self, media_id: int, position: int) -> None:
        with self.transaction() as cur:
            cur.execute("UPDATE media SET position = ? WHERE id = ?", (max(0, int(position)), int(media_id)))

    # -- quiz --------------------------------------------------------------
    def record_quiz(self, language: str, topic: str, score: int, total: int) -> int:
        now = int(self.clock())
        with self.transaction() as cur:
            row = cur.execute(
                "SELECT best, attempts FROM quiz_scores WHERE language = ? AND topic = ?", (language, topic)
            ).fetchone()
            best = max(score, row["best"] if row else 0)
            attempts = (row["attempts"] if row else 0) + 1
            cur.execute(
                "INSERT INTO quiz_scores (language, topic, best, attempts, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(language, topic) DO UPDATE SET best = excluded.best, attempts = excluded.attempts,"
                " updated_at = excluded.updated_at",
                (language, topic, best, attempts, now),
            )
            return best

    def quiz_best(self, language: str, topic: str) -> int | None:
        row = self.conn.execute(
            "SELECT best FROM quiz_scores WHERE language = ? AND topic = ?", (language, topic)
        ).fetchone()
        return row["best"] if row else None

    def quiz_scores(self, language: str | None = None) -> dict[tuple[str, str], dict]:
        sql, args = "SELECT * FROM quiz_scores", ()
        if language:
            sql += " WHERE language = ?"
            args = (language,)
        return {(row["language"], row["topic"]): dict(row) for row in self.conn.execute(sql, args)}

    # -- imported cards ----------------------------------------------------
    def add_cards(
        self,
        cards: Iterable[dict],
        deck_id: str,
        language: str,
        topic: str,
        source: str,
        policy: str = "skip",
        log: tuple[str, str, str, str] | None = None,
    ) -> tuple[int, int]:
        """Insert imported cards in one transaction. Returns (added, skipped).

        ``log`` is ``(kind, label, digest, policy)`` and is written in the same
        transaction, so an import is either complete or absent.
        """
        added = skipped = 0
        now = int(self.clock())
        with self.transaction() as cur:
            for card in cards:
                existing = cur.execute(
                    "SELECT 1 FROM imported_cards WHERE card_id = ?", (card["id"],)
                ).fetchone()
                if existing is None:
                    existing = cur.execute(
                        "SELECT 1 FROM imported_cards WHERE language = ? AND front = ? AND back = ?",
                        (language, card["front"], card["back"]),
                    ).fetchone()
                if existing is not None:
                    if policy != "merge":
                        skipped += 1
                        continue
                    cur.execute(
                        "UPDATE imported_cards SET front = ?, back = ?, accept = ?, tags = ?, topic = ?, deck_id = ?,"
                        " audio = ?, image = ? WHERE card_id = ?",
                        (
                            card["front"],
                            card["back"],
                            json.dumps(card.get("accept", []), ensure_ascii=False),
                            json.dumps(card.get("tags", []), ensure_ascii=False),
                            topic,
                            deck_id,
                            str(card.get("audio", "")),
                            str(card.get("image", "")),
                            card["id"],
                        ),
                    )
                    skipped += 1
                    continue
                cur.execute(
                    "INSERT INTO imported_cards (card_id, deck_id, language, topic, front, back, accept, tags, source,"
                    " audio, image, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        card["id"],
                        deck_id,
                        language,
                        topic,
                        card["front"],
                        card["back"],
                        json.dumps(card.get("accept", []), ensure_ascii=False),
                        json.dumps(card.get("tags", []), ensure_ascii=False),
                        source,
                        str(card.get("audio", "")),
                        str(card.get("image", "")),
                        now,
                    ),
                )
                added += 1
            if log is not None:
                kind, label, digest, logged_policy = log
                cur.execute(
                    "INSERT INTO import_log (kind, source, sha256, imported_at, added, skipped, policy)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (kind, label, digest, now, added, skipped, logged_policy),
                )
        return added, skipped

    def imported_cards(self, language: str | None = None, topic: str | None = None) -> list[dict]:
        sql = "SELECT * FROM imported_cards"
        clauses, args = [], []
        if language:
            clauses.append("language = ?")
            args.append(language)
        if topic:
            clauses.append("topic = ?")
            args.append(topic)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at, card_id"
        result = []
        for row in self.conn.execute(sql, args):
            item = dict(row)
            item["accept"] = json.loads(item["accept"] or "[]")
            item["tags"] = json.loads(item["tags"] or "[]")
            result.append(item)
        return result

    def imported_topics(self, language: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT topic FROM imported_cards WHERE language = ? ORDER BY topic", (language,)
        )
        return [row["topic"] for row in rows]

    def count_imported(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM imported_cards").fetchone()[0]

    def log_import(self, kind: str, source: str, digest: str, added: int, skipped: int, policy: str) -> None:
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO import_log (kind, source, sha256, imported_at, added, skipped, policy)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (kind, source, digest, int(self.clock()), added, skipped, policy),
            )

    def import_log(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM import_log ORDER BY id DESC")]

    # -- legacy counters ---------------------------------------------------
    def set_counter(self, name: str, value: int) -> None:
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO legacy_counters (name, value, imported_at) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value = excluded.value, imported_at = excluded.imported_at",
                (name, int(value), int(self.clock())),
            )

    def counter(self, name: str, default: int = 0) -> int:
        row = self.conn.execute("SELECT value FROM legacy_counters WHERE name = ?", (name,)).fetchone()
        return row["value"] if row else default

    def legacy_counters(self) -> dict[str, int]:
        return {row["name"]: row["value"] for row in self.conn.execute("SELECT name, value FROM legacy_counters")}

    def import_legacy(
        self,
        *,
        states: list[dict],
        quizzes: list[tuple[str, str, int]],
        settings: dict[str, Any],
        counters: dict[str, int],
        marker_key: str,
        marker: dict,
    ) -> None:
        """Write a v0.1 import in one transaction.

        Existing settings win: the import never overwrites newer preferences.
        Quiz scores keep their best value and do not invent attempt counts.
        No review events are created, so no history or streak is fabricated.
        """
        now = int(self.clock())
        with self.transaction() as cur:
            for entry in states:
                _upsert_state(cur, entry["card_id"], entry["deck_id"], entry["language"], entry["scheduler"], entry["state"], now)
            for language, topic, best in quizzes:
                cur.execute(
                    "INSERT OR IGNORE INTO quiz_scores (language, topic, best, attempts, updated_at) VALUES (?, ?, ?, 0, ?)",
                    (language, topic, int(best), now),
                )
            for key, value in settings.items():
                if is_secret_key(key):
                    continue
                cur.execute(
                    "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value, ensure_ascii=False), now),
                )
            for name, value in counters.items():
                cur.execute(
                    "INSERT INTO legacy_counters (name, value, imported_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                    (name, int(value), now),
                )
            cur.execute(
                "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (marker_key, json.dumps(marker, ensure_ascii=False), now),
            )

    # -- statistics --------------------------------------------------------
    def daily_counts(self, days: int = 365) -> list[dict]:
        """Reviews per local day, oldest first, for the last ``days`` days."""
        today = date.fromisoformat(local_day(self.clock()))
        start = (today - timedelta(days=days - 1)).isoformat()
        rows = self.conn.execute(
            "SELECT local_day, COUNT(*) AS reviews, SUM(CASE WHEN rating >= 2 THEN 1 ELSE 0 END) AS correct"
            " FROM review_events WHERE local_day >= ? GROUP BY local_day ORDER BY local_day",
            (start,),
        )
        return [{"day": row["local_day"], "reviews": row["reviews"], "correct": row["correct"] or 0} for row in rows]

    def accuracy_over_time(self, days: int = 30) -> list[dict]:
        return [dict(item, accuracy=item["correct"] / item["reviews"]) for item in self.daily_counts(days)]

    def streak(self, today: str | None = None) -> int:
        """Consecutive local days with at least one review, ending today or yesterday."""
        today = today or local_day(self.clock())
        rows = self.conn.execute("SELECT DISTINCT local_day FROM review_events ORDER BY local_day DESC")
        days = [row["local_day"] for row in rows]
        if not days:
            return 0
        expected = date.fromisoformat(today)
        if days[0] != today:
            expected -= timedelta(days=1)
            if days[0] != expected.isoformat():
                return 0
        count = 0
        for day in days:
            if day == expected.isoformat():
                count += 1
                expected -= timedelta(days=1)
            elif day > expected.isoformat():
                continue
            else:
                break
        return count

    def reviewed_today(self, today: str | None = None) -> int:
        today = today or local_day(self.clock())
        return self.conn.execute(
            "SELECT COUNT(*) FROM review_events WHERE local_day = ?", (today,)
        ).fetchone()[0]

    def accuracy(self, language: str | None = None) -> float | None:
        sql = "SELECT COUNT(*) AS n, SUM(CASE WHEN rating >= 2 THEN 1 ELSE 0 END) AS ok FROM review_events"
        args: tuple = ()
        if language:
            sql += " WHERE language = ?"
            args = (language,)
        row = self.conn.execute(sql, args).fetchone()
        return None if not row["n"] else row["ok"] / row["n"]

    def weakest_cards(self, language: str | None = None, deck_id: str | None = None, limit: int = 10) -> list[dict]:
        sql = (
            "SELECT card_id, deck_id, language, COUNT(*) AS reviews,"
            " SUM(CASE WHEN rating >= 2 THEN 1 ELSE 0 END) AS correct,"
            " MAX(reviewed_at) AS last_review"
            " FROM review_events"
        )
        clauses, args = [], []
        if language:
            clauses.append("language = ?")
            args.append(language)
        if deck_id:
            clauses.append("deck_id = ?")
            args.append(deck_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " GROUP BY card_id HAVING reviews > 0 ORDER BY (CAST(correct AS REAL) / reviews), reviews DESC, last_review DESC LIMIT ?"
        args.append(limit)
        result = []
        for row in self.conn.execute(sql, args):
            item = dict(row)
            item["accuracy"] = item["correct"] / item["reviews"]
            state = self.card_state(item["card_id"])
            item["lapses"] = state["lapses"] if state else 0
            item["due"] = state["due"] if state else 0
            result.append(item)
        return result

    # -- backup ------------------------------------------------------------
    def snapshot(self, destination: Path | str) -> Path:
        """Write a consistent copy of the database with SQLite's backup API."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.with_name(destination.name + ".tmp")
        target = sqlite3.connect(str(tmp))
        try:
            with target:
                self.conn.backup(target)
        finally:
            target.close()
        tmp.replace(destination)
        return destination

    def integrity_check(self) -> bool:
        row = self.conn.execute("PRAGMA integrity_check").fetchone()
        return bool(row) and row[0] == "ok"


def _upsert_state(cur: sqlite3.Cursor, card_id: str, deck_id: str, language: str, scheduler: str, state: dict, now: int) -> None:
    cur.execute(
        "INSERT INTO card_state (card_id, deck_id, language, step, interval, ease, lapses, reps, due,"
        " last_review, stability, difficulty, raw, scheduler, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(card_id) DO UPDATE SET deck_id = excluded.deck_id, language = excluded.language,"
        " step = excluded.step, interval = excluded.interval, ease = excluded.ease, lapses = excluded.lapses,"
        " reps = excluded.reps, due = excluded.due, last_review = excluded.last_review,"
        " stability = excluded.stability, difficulty = excluded.difficulty, raw = excluded.raw,"
        " scheduler = excluded.scheduler, updated_at = excluded.updated_at",
        (
            card_id,
            deck_id,
            language,
            int(state.get("step", 0)),
            float(state.get("interval", 0)),
            float(state.get("ease", 2.5)),
            int(state.get("lapses", 0)),
            int(state.get("reps", 0)),
            int(state.get("due", 0)),
            int(state.get("last_review", 0)),
            float(state.get("stability", 0)),
            float(state.get("difficulty", 0)),
            json.dumps(state["raw"], ensure_ascii=False) if state.get("raw") else None,
            scheduler,
            now,
        ),
    )


def _word_key(word: str) -> str:
    """Case-folded, single-spaced form used as the word status key."""
    return " ".join((word or "").split()).casefold().strip(".,;:!?¡¿\"'«»“”")


def _state_row(row: sqlite3.Row) -> dict:
    item = dict(row)
    try:
        item["raw"] = json.loads(item["raw"]) if item["raw"] else None
    except ValueError:
        item["raw"] = None
    return item
