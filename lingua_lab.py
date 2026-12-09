"""Lingua Lab: native multilingual study desk.

This file is the entry point only. Deck I/O, scheduling and persistence live in
:mod:`core`; model and speech adapters in :mod:`engine`; views in :mod:`ui`.
"""
from __future__ import annotations

from core.decks import LANGUAGES, NOTES, TOPICS, deck
from core.paths import profile_path
from core.profile import Profile, arrange_deck, read_profile, review_record, store_profile
from core.scheduler import Rating
from ui.app import LinguaLab, main

__all__ = [
    "LANGUAGES",
    "NOTES",
    "Profile",
    "Rating",
    "TOPICS",
    "LinguaLab",
    "arrange_deck",
    "deck",
    "main",
    "profile_path",
    "read_profile",
    "review_record",
    "store_profile",
]

if __name__ == "__main__":
    main()
