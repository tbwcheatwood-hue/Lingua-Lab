"""Answer checking and word comparison."""
from __future__ import annotations

import pytest

from core.decks import Card
from core.textnorm import (
    accepted_answers,
    check_answer,
    cloze_prompt,
    compare_words,
    comparison_text,
    confusable_answers,
    fold_accents,
    normalize,
)


def test_normalize_whitespace_unicode_and_punctuation():
    assert normalize("  ¿CUÁNTO   cuesta?  ") == "cuánto cuesta"
    assert normalize("L’addition, s’il vous plaît") == "laddition sil vous plaît"
    assert normalize("Ｅｓｐａｎ̃ａ") == "españa", "NFKC plus case folding"
    assert normalize("") == ""


def test_accepts_alternatives_stored_with_the_card():
    expected = accepted_answers("Obrigado", ["Obrigado", "Obrigada"])
    assert check_answer("obrigada", expected)["ok"]
    assert check_answer("Obrigado!", expected)["ok"]
    assert not check_answer("obrigadoo", expected)["ok"]


def test_missing_accent_is_accepted_with_the_standard_spelling():
    result = check_answer("si", ["sí"])
    assert result["ok"] and result["accent_only"]
    assert result["standard"] == "sí"


def test_meaning_changing_accent_pairs_are_kept_apart():
    confusable = confusable_answers(["sí", "si"])
    assert "si" in confusable
    assert not check_answer("si", ["sí"], confusable=confusable)["ok"]
    assert check_answer("si", ["si"], confusable=confusable)["ok"]


def test_fold_accents_removes_marks_only():
    assert fold_accents("Sí, señor") == "si senor"
    assert fold_accents("日本") == "日本"


def test_empty_answer_is_never_accepted():
    assert not check_answer("   ", ["Hola"])["ok"]


def test_cloze_uses_an_explicit_blank_first():
    card = Card(id="x", front="Hello", back="Agua, por favor", cloze="Me trae ___")
    prompt, answer = cloze_prompt(card)
    assert prompt == "Me trae ___"
    assert answer == "Agua, por favor"


def test_cloze_blanks_the_last_word_or_asks_a_single_word():
    phrase = Card(id="a", front="Water, please", back="Agua, por favor")
    assert cloze_prompt(phrase) == ("Water, please: Agua, por ___", "favor")
    single = Card(id="b", front="Hello", back="Hola")
    assert cloze_prompt(single) == ("Hello", "Hola")


def test_word_comparison_ignores_accents_and_punctuation_but_reports_differences():
    same = compare_words("Un café, por favor", "un cafe por favor")
    assert same["matched"] == same["total"] == 4
    assert same["missing"] == [] and same["extra"] == []

    partial = compare_words("¿Cuánto cuesta?", "cuanto es")
    assert partial["matched"] == 1
    assert partial["missing"] == ["cuesta"]
    assert partial["extra"] == ["es"]

    text = comparison_text(partial)
    assert "Heard: cuanto es" in text
    assert "Not heard: cuesta" in text
    assert "not a pronunciation score" in text


@pytest.mark.parametrize("target,heard", [("Hola", ""), ("", "hola"), ("", "")])
def test_word_comparison_handles_empty_sides(target, heard):
    result = compare_words(target, heard)
    assert result["total"] == len(result["target"])
    assert result["ratio"] <= 1.0
