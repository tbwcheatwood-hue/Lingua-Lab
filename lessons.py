"""Compatibility shim.

Deck data and lookup live in :mod:`core.decks`. This module keeps the v0.1
``import lessons`` path working. Do not add new code here.
"""
from __future__ import annotations

from core.decks import LANGUAGES, NOTES, TOPICS, deck, language_names, note, topic_names

__all__ = [
    "LANGUAGES",
    "NOTES",
    "TOPICS",
    "deck",
    "language_names",
    "note",
    "topic_names",
]
