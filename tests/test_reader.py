"""Text and EPUB import, tokenising and the comprehension meter."""
from __future__ import annotations

import json
import zipfile

import pytest

from core.reader import (
    Document,
    ReaderError,
    comprehension,
    decode_position,
    document_from_row,
    html_to_text,
    import_epub,
    import_file,
    import_text,
    meter_text,
    tokenize,
)

EPUB_CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def make_epub(path, pages):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", EPUB_CONTAINER)
        for name, title, body in pages:
            archive.writestr(
                name,
                f"<?xml version='1.0'?><html><head><title>{title}</title></head>"
                f"<body><h1>{title}</h1><p>{body}</p><script>alert('x')</script></body></html>",
            )
    return path


def test_import_text_and_token_positions():
    document = import_text("A café", "Hola, ¿quieres un café?  ¡Sí!")
    assert document.kind == "text"
    tokens = tokenize(document.text)
    assert [token.text for token in tokens] == ["Hola", "quieres", "un", "café", "Sí"]
    assert document.text[tokens[3].start : tokens[3].end] == "café"
    assert tokenize("") == []


def test_comprehension_uses_unique_words_and_status():
    text = "Hola hola, quiero un café. Quiero un té."
    statuses = {"hola": "known", "quiero": "learning"}
    result = comprehension(text, statuses)
    assert result["unique"] == 5
    assert result["known"] == 1
    assert result["learning"] == 1
    assert result["unknown"] == 3
    assert result["known_percent"] == pytest.approx(20)
    assert "Known 20%" in meter_text(result)
    assert meter_text(comprehension("", {})) == "No words in this text yet."


def test_epub_import_strips_markup_and_scripts(tmp_path):
    path = make_epub(
        tmp_path / "book.epub",
        [
            ("OEBPS/ch1.xhtml", "Chapter one", "Hola, mundo."),
            ("OEBPS/ch2.html", "Chapter two", "Buenos días."),
        ],
    )
    document = import_epub(path)
    assert len(document.chapters) == 2
    assert document.chapters[0].title == "Chapter one"
    assert "Hola, mundo." in document.chapters[0].text
    assert "alert" not in document.chapters[0].text
    assert document.kind == "epub"


def test_epub_saved_content_round_trips(tmp_path):
    path = make_epub(tmp_path / "book.epub", [("OEBPS/ch1.xhtml", "One", "Hola.")])
    document = import_epub(path)
    row = {"title": document.title, "kind": "epub", "content": document.to_content()}
    restored = document_from_row(row)
    assert restored.chapters[0].text == document.chapters[0].text
    plain = document_from_row({"title": "Plain", "kind": "text", "content": "Uno dos."})
    assert plain.chapters[0].text == "Uno dos."


def test_epub_rejects_unsafe_paths_and_bad_files(tmp_path):
    unsafe = tmp_path / "unsafe.epub"
    with zipfile.ZipFile(unsafe, "w") as archive:
        archive.writestr("../evil.xhtml", "<p>no</p>")
    with pytest.raises(ReaderError):
        import_epub(unsafe)
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ReaderError):
        import_epub(bad)
    empty = tmp_path / "empty.epub"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("META-INF/container.xml", EPUB_CONTAINER)
    with pytest.raises(ReaderError):
        import_file(empty)


def test_import_file_reads_txt_and_rejects_empty(tmp_path):
    path = tmp_path / "story.txt"
    path.write_text("Un café, por favor.", encoding="utf-8")
    assert import_file(path).chapters[0].text == "Un café, por favor."
    empty = tmp_path / "empty.txt"
    empty.write_text("   ", encoding="utf-8")
    with pytest.raises(ReaderError):
        import_file(empty)
    with pytest.raises(ReaderError):
        import_file(tmp_path / "missing.txt")


def test_html_to_text_keeps_paragraph_breaks():
    text = html_to_text("<p>Uno</p><p>Dos<script>bad()</script></p>")
    assert "Uno" in text and "Dos" in text
    assert "bad" not in text


def test_position_encoding():
    document = Document("t", "epub", ())
    assert document.position_for(2, 7) == 2_000_007
    assert decode_position(2_000_007) == (2, 7)
    assert document.to_content() == json.dumps({"chapters": []})
