"""Conjugation rules, filters and accent-strict checking."""
from __future__ import annotations

import random

import pytest

from core.conjugation import PRONOUNS, TENSES, Conjugator, check_conjugation


@pytest.fixture
def conjugator():
    return Conjugator()


def test_regular_verbs_in_four_tenses(conjugator):
    assert conjugator.conjugate("hablar", "present", "yo") == "hablo"
    assert conjugator.conjugate("hablar", "preterite", "tú") == "hablaste"
    assert conjugator.conjugate("hablar", "imperfect", "nosotros") == "hablábamos"
    assert conjugator.conjugate("hablar", "subjunctive", "ellos/ellas/ustedes") == "hablen"
    assert conjugator.conjugate("comer", "present", "él/ella/usted") == "come"
    assert conjugator.conjugate("vivir", "preterite", "yo") == "viví"
    assert conjugator.conjugate("vivir", "subjunctive", "vosotros") == "viváis"


def test_irregular_verbs(conjugator):
    assert conjugator.conjugate("ser", "present", "yo") == "soy"
    assert conjugator.conjugate("estar", "preterite", "tú") == "estuviste"
    assert conjugator.conjugate("ir", "imperfect", "nosotros") == "íbamos"
    assert conjugator.conjugate("tener", "subjunctive", "yo") == "tenga"
    assert conjugator.conjugate("dormir", "preterite", "él/ella/usted") == "durmió"
    assert conjugator.conjugate("decir", "present", "nosotros") == "decimos"


def test_every_verb_answer_is_filled(conjugator):
    for verb in conjugator.verbs.values():
        for tense in TENSES:
            forms = conjugator.forms(verb.infinitive, tense)
            assert len(forms) == len(PRONOUNS)
            assert all(forms)


def test_filters_and_seeded_questions(conjugator):
    rng = random.Random(7)
    regular = conjugator.question(tense="preterite", pattern="regular", rng=rng)
    assert regular["regular"] is True and regular["tense"] == "preterite"
    irregular = conjugator.question(pattern="irregular", pronoun="tú", rng=random.Random(3))
    assert irregular["regular"] is False and irregular["pronoun"] == "tú"
    assert irregular["answer"] == conjugator.conjugate(irregular["infinitive"], irregular["tense"], "tú")
    with pytest.raises(ValueError):
        conjugator.question(pattern="weird")


def test_unknown_verb_and_tense_are_errors(conjugator):
    with pytest.raises(KeyError):
        conjugator.conjugate("falar", "present", "yo")
    with pytest.raises(KeyError):
        conjugator.conjugate("hablar", "future", "yo")
    with pytest.raises(KeyError):
        conjugator.conjugate("hablar", "present", "nosotres")


def test_check_keeps_accented_tense_forms_apart():
    question = {"answer": "hablé", "infinitive": "hablar", "tense": "preterite", "pronoun": "yo"}
    assert check_conjugation("hablé", question)["ok"] is True
    accent = check_conjugation("hable", question)
    assert accent["ok"] is False and accent["accent_only"] is True
    assert "Standard spelling: hablé" in accent["message"]
    wrong = check_conjugation("hablo", question)
    assert wrong["ok"] is False and wrong["accent_only"] is False
    assert "Answer: hablé" in wrong["message"]
