"""Offline dictionary packs and frequency tiers."""
from __future__ import annotations

import json
import sqlite3
import struct

import pytest

from core.dictionary import DictionaryIndex, Entry, fold_key, word_key
from core.frequency import FrequencyIndex, FrequencyList, tier_for


def test_word_key_strips_punctuation_and_folds_case():
    assert word_key("  ¡Café,  por favor! ") == "café por favor"
    assert word_key("¿Qué?") == "qué"
    assert fold_key("Sí") == "si"


def test_json_pack_with_object_entries(tmp_path):
    pack = tmp_path / "es.json"
    pack.write_text(
        json.dumps(
            {
                "language": "es",
                "words": [
                    {"term": "café", "definitions": ["coffee", "café (place)"], "grammar": "noun", "pos": "m"},
                    {"term": "hola", "meaning": "hello"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    index = DictionaryIndex(tmp_path)
    entry = index.lookup("¡Café!")
    assert entry is not None and entry.definitions[0] == "coffee"
    assert entry.grammar == "noun"
    assert index.lookup("CAFE").term == "café", "an accent-free lookup falls back to the folded key"
    assert index.lookup("nothing") is None
    assert "1 pack" in index.describe()
    index.close()


def test_yomitan_term_bank_arrays(tmp_path):
    (tmp_path / "ja.json").write_text(
        json.dumps(
            [["食べる", "たべる", "v1", "", 100, ["to eat", {"content": "to consume"}]]],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    entry = DictionaryIndex(tmp_path).lookup("食べる")
    assert entry.reading == "たべる"
    assert entry.definitions == ("to eat", "to consume")


def test_stardict_pack(tmp_path):
    words = {"hola": "hello\nused as a greeting", "adiós": "goodbye"}
    index_entries = []
    data = b""
    for word, definition in words.items():
        raw = definition.encode("utf-8")
        index_entries.append(word.encode("utf-8") + b"\x00" + struct.pack(">II", len(data), len(raw)))
        data += raw
    (tmp_path / "es.ifo").write_text(
        "StarDict's dict ifo file\nversion=2.4.2\nwordcount=2\nidxfilesize=1000\nbookname=Spanish Test\n",
        encoding="utf-8",
    )
    (tmp_path / "es.idx").write_bytes(b"".join(index_entries))
    (tmp_path / "es.dict").write_bytes(data)
    entry = DictionaryIndex(tmp_path).lookup("hola")
    assert entry is not None
    assert entry.definitions[0] == "hello"
    assert entry.definitions[1] == "used as a greeting"
    assert DictionaryIndex(tmp_path).lookup("adiós").definitions[0] == "goodbye"


def test_sqlite_pack(tmp_path):
    database = tmp_path / "wiktionary.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE entries (word TEXT, definition TEXT)")
        conn.execute("INSERT INTO entries VALUES ('agua', '[\"water\"]')")
    entry = DictionaryIndex(tmp_path).lookup("agua")
    assert entry.definitions == ("water",)
    assert entry.source == "wiktionary.db"


def test_bad_pack_is_reported_and_others_still_load(tmp_path):
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "ok.json").write_text(json.dumps([{"term": "pan", "definition": "bread"}]), encoding="utf-8")
    index = DictionaryIndex(tmp_path)
    assert index.lookup("pan").definitions == ("bread",)
    assert index.errors and "broken.json" in index.errors[0]
    assert index.describe().endswith("1 pack(s) could not be read.")


def test_no_pack_explains_itself(tmp_path):
    index = DictionaryIndex(tmp_path)
    assert index.available is False
    assert index.lookup("hola") is None
    assert "No offline dictionary packs" in index.describe()


def test_entry_display_and_meaning():
    entry = Entry(term="hola", definitions=("hello", "hi"), reading="", grammar="interjection", source="es.json")
    assert entry.meaning() == "hello"
    text = entry.display()
    assert "interjection" in text and "• hello" in text and "Source: es.json" in text


def test_frequency_text_list_and_tiers(tmp_path):
    (tmp_path / "es.txt").write_text("hola\ncafé\nagua\n", encoding="utf-8")
    index = FrequencyIndex(tmp_path)
    assert index.rank("es-419", "café") == 2
    assert index.tier("es-419", "hola") == "Top 1k"
    assert index.tier("es-419", "unknown") == "Unranked"
    assert index.badge("es-419", "hola") == "Frequency: Top 1k (rank 1)"
    assert index.for_language("es-419").sorted_by_rank(["agua", "zzz", "hola"]) == ["hola", "agua", "zzz"]


def test_frequency_json_list_and_tier_boundaries(tmp_path):
    words = [f"w{index}" for index in range(1, 12_000)]
    (tmp_path / "fr.json").write_text(json.dumps({"language": "fr", "words": words}), encoding="utf-8")
    index = FrequencyIndex(tmp_path)
    assert index.tier("fr", "w1000") == "Top 1k"
    assert index.tier("fr", "w1001") == "Top 5k"
    assert index.tier("fr", "w5001") == "Top 10k"
    assert index.tier("fr", "w10001") == "Rare"
    assert tier_for(None) == "Unranked"


def test_frequency_missing_list_is_unranked(tmp_path):
    index = FrequencyIndex(tmp_path)
    assert index.rank("es", "hola") is None
    assert "No frequency lists loaded" in index.describe()


def test_frequency_list_survives_duplicates_and_comments(tmp_path):
    (tmp_path / "es.txt").write_text("# comment\nhola\nhola\n\nadiós\n", encoding="utf-8")
    index = FrequencyIndex(tmp_path)
    index.load()
    item: FrequencyList = index.lists["es"]
    assert item.size == 2 and item.rank("hola") == 1 and item.rank("adiós") == 2
