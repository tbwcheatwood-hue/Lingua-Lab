"""Text and EPUB import, token positions, and the comprehension meter.

EPUB is read with the standard library (a zip of XHTML documents), so reading
works without ebooklib. A saved text stores chapter titles and text; the reader
saves the chapter and line so the same place opens next time.
"""
from __future__ import annotations

import html
import json
import posixpath
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

MAX_TEXT_BYTES = 20 * 1024 * 1024
MAX_EPUB_TOTAL_BYTES = 50 * 1024 * 1024
MAX_EPUB_PAGE_BYTES = 5 * 1024 * 1024
MAX_CHAPTERS = 500
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
CHAPTER_SEPARATOR = "\f"


class ReaderError(ValueError):
    """The file cannot be imported as reading text."""


@dataclass(frozen=True)
class Chapter:
    title: str
    text: str


@dataclass(frozen=True)
class Document:
    title: str
    kind: str
    chapters: tuple[Chapter, ...]

    @property
    def text(self) -> str:
        return CHAPTER_SEPARATOR.join(chapter.text for chapter in self.chapters)

    def to_content(self) -> str:
        return json.dumps(
            {"chapters": [{"title": chapter.title, "text": chapter.text} for chapter in self.chapters]},
            ensure_ascii=False,
        )

    def position_for(self, chapter: int, line: int) -> int:
        return max(0, int(chapter)) * 1_000_000 + max(0, int(line))


def decode_position(position: int) -> tuple[int, int]:
    position = max(0, int(position))
    return position // 1_000_000, position % 1_000_000


class _HtmlText(HTMLParser):
    BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "section"}
    SKIP = {"script", "style", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(value: str) -> str:
    parser = _HtmlText()
    try:
        parser.feed(value)
        parser.close()
        return parser.text()
    except Exception:  # noqa: BLE001 - malformed HTML must not abort an import
        return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def import_file(path: Path | str) -> Document:
    path = Path(path)
    if not path.is_file():
        raise ReaderError(f"No file at {path}.")
    if path.stat().st_size > MAX_TEXT_BYTES:
        raise ReaderError("That file is larger than 20 MB.")
    if path.suffix.lower() == ".epub":
        return import_epub(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = path.read_text(encoding="cp1252")
        except UnicodeDecodeError as exc:
            raise ReaderError(f"{path.name} is not UTF-8 or Windows-1252 text.") from exc
    return import_text(path.stem, text)


def import_text(title: str, text: str, kind: str = "text") -> Document:
    text = (text or "").strip()
    if not text:
        raise ReaderError("There is no text to read.")
    return Document(title=" ".join(title.split())[:120] or "Untitled", kind=kind, chapters=(Chapter("Text", text),))


def _xml_name(tag: str) -> str:
    """Local part of an XML tag, with or without a namespace."""
    return tag.rsplit("}", 1)[-1].lower()


def _spine_pages(archive: zipfile.ZipFile, names: set[str]) -> list[str] | None:
    """Return the OPF spine order, or None when the EPUB has no usable OPF."""
    try:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        rootfile = next((item for item in container.iter() if _xml_name(item.tag) == "rootfile"), None)
        opf_name = (rootfile.get("full-path") if rootfile is not None else "") or ""
        if not opf_name:
            return None
        package = ElementTree.fromstring(archive.read(opf_name))
    except (KeyError, ElementTree.ParseError, OSError):
        return None

    manifest: dict[str, str] = {}
    for item in package.iter():
        if _xml_name(item.tag) != "item":
            continue
        item_id = item.get("id") or ""
        href = item.get("href") or ""
        if item_id and href:
            manifest[item_id] = href
    base = posixpath.dirname(opf_name)
    pages: list[str] = []
    for item in package.iter():
        if _xml_name(item.tag) != "itemref":
            continue
        href = manifest.get(item.get("idref") or "")
        if not href:
            continue
        path = unquote(href.split("#", 1)[0])
        if "://" in path:
            continue
        candidate = posixpath.normpath(posixpath.join(base, path)).lstrip("/")
        if candidate in names and candidate.lower().endswith((".xhtml", ".html", ".htm")):
            pages.append(candidate)
    return pages or None


def import_epub(path: Path | str) -> Document:
    path = Path(path)
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ReaderError(f"{path.name} is not a valid EPUB archive: {exc}") from None
    with archive:
        infos = {info.filename: info for info in archive.infolist() if not info.is_dir()}
        names = set(infos)
        for name in infos:
            if name.startswith("/") or ".." in name.split("/"):
                raise ReaderError(f"The EPUB contains an unsafe path: {name!r}")
        # Follow the book's spine so chapters keep the author's order and
        # navigation/cover pages that are not in the spine are left out.
        pages = _spine_pages(archive, names)
        if pages is None:
            pages = sorted(
                name
                for name in infos
                if name.lower().endswith((".xhtml", ".html", ".htm")) and not name.startswith("META-INF/")
            )
        if not pages:
            raise ReaderError("This EPUB has no readable XHTML pages.")
        pages = pages[:MAX_CHAPTERS]
        for page in pages:
            if infos[page].file_size > MAX_EPUB_PAGE_BYTES:
                raise ReaderError(f"The EPUB page {page!r} is larger than 5 MB uncompressed.")
        if sum(info.file_size for info in infos.values()) > MAX_EPUB_TOTAL_BYTES:
            raise ReaderError("The EPUB is larger than 50 MB uncompressed.")
        chapters = []
        for page in pages:
            raw = archive.read(page).decode("utf-8", "replace")
            text = html_to_text(raw)
            if not text.strip():
                continue
            title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, flags=re.S | re.I)
            heading = re.search(r"<h[1-2][^>]*>(.*?)</h[1-2]>", raw, flags=re.S | re.I)
            label = (heading or title_match)
            chapter_title = html_to_text(label.group(1)).strip() if label else f"Part {len(chapters) + 1}"
            chapters.append(Chapter(chapter_title[:120] or f"Part {len(chapters) + 1}", text))
    if not chapters:
        raise ReaderError("This EPUB has no text pages.")
    return Document(title=path.stem[:120] or "EPUB", kind="epub", chapters=tuple(chapters))


def document_from_row(row: dict) -> Document:
    """Rebuild a saved text row from the database."""
    try:
        data = json.loads(row.get("content") or "")
        chapters = [
            Chapter(str(item.get("title") or f"Part {index + 1}")[:120], str(item.get("text") or ""))
            for index, item in enumerate(data.get("chapters") or [])
        ]
    except (ValueError, AttributeError):
        chapters = []
    if not chapters:
        chapters = [Chapter("Text", row.get("content") or "")]
    return Document(title=row.get("title") or "Untitled", kind=row.get("kind") or "text", chapters=tuple(chapters))


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    text: str
    key: str


def tokenize(text: str) -> list[Token]:
    from core.dictionary import word_key

    return [Token(match.start(), match.end(), match.group(0), word_key(match.group(0))) for match in WORD.finditer(text)]


def status_for(word: str, statuses: dict[str, str]) -> str:
    from core.dictionary import word_key

    return statuses.get(word_key(word), "unknown")


def comprehension(text: str, statuses: dict[str, str]) -> dict:
    """Known/learning/unknown counts and the known share of unique words."""
    tokens = tokenize(text)
    counts = {"known": 0, "learning": 0, "unknown": 0}
    unique: dict[str, str] = {}
    for token in tokens:
        mode = statuses.get(token.key, "unknown")
        counts[mode] += 1
        unique[token.key] = mode
    unique_counts = {"known": 0, "learning": 0, "unknown": 0}
    for mode in unique.values():
        unique_counts[mode] += 1
    total_unique = len(unique)
    return {
        "tokens": len(tokens),
        "unique": total_unique,
        "known": unique_counts["known"],
        "learning": unique_counts["learning"],
        "unknown": unique_counts["unknown"],
        "token_counts": counts,
        "known_percent": (unique_counts["known"] / total_unique * 100) if total_unique else 0.0,
    }


def meter_text(result: dict) -> str:
    if not result["unique"]:
        return "No words in this text yet."
    return (
        f"Known {result['known_percent']:.0f}% of {result['unique']} unique words "
        f"({result['known']} known · {result['learning']} learning · {result['unknown']} unknown)"
    )


__all__ = [
    "CHAPTER_SEPARATOR",
    "Chapter",
    "Document",
    "ReaderError",
    "Token",
    "comprehension",
    "decode_position",
    "document_from_row",
    "html_to_text",
    "import_epub",
    "import_file",
    "import_text",
    "meter_text",
    "status_for",
    "tokenize",
]
