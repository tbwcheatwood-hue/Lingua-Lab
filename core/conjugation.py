"""Spanish conjugation rules and the rapid-fire drill.

Regular verbs are generated from their endings. Common irregular verbs carry
their forms. The drill can filter by tense, pronoun and regular/irregular, and
checks accents exactly: ``hable`` and ``hablé`` are different answers.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from core.textnorm import check_answer

PRONOUNS = ("yo", "tú", "él/ella/usted", "nosotros", "vosotros", "ellos/ellas/ustedes")
TENSES = {
    "present": "Presente",
    "preterite": "Pretérito",
    "imperfect": "Imperfecto",
    "subjunctive": "Subjuntivo",
}
REGULAR_ENDINGS = {
    "ar": {
        "present": ("o", "as", "a", "amos", "áis", "an"),
        "preterite": ("é", "aste", "ó", "amos", "asteis", "aron"),
        "imperfect": ("aba", "abas", "aba", "ábamos", "abais", "aban"),
        "subjunctive": ("e", "es", "e", "emos", "éis", "en"),
    },
    "er": {
        "present": ("o", "es", "e", "emos", "éis", "en"),
        "preterite": ("í", "iste", "ió", "imos", "isteis", "ieron"),
        "imperfect": ("ía", "ías", "ía", "íamos", "íais", "ían"),
        "subjunctive": ("a", "as", "a", "amos", "áis", "an"),
    },
    "ir": {
        "present": ("o", "es", "e", "imos", "ís", "en"),
        "preterite": ("í", "iste", "ió", "imos", "isteis", "ieron"),
        "imperfect": ("ía", "ías", "ía", "íamos", "íais", "ían"),
        "subjunctive": ("a", "as", "a", "amos", "áis", "an"),
    },
}


@dataclass(frozen=True)
class Verb:
    infinitive: str
    meaning: str
    forms: dict
    regular: bool = False

    @property
    def ending(self) -> str:
        return self.infinitive[-2:]


def _verb(infinitive: str, meaning: str, forms: dict | None = None) -> Verb:
    return Verb(infinitive, meaning, forms or {}, regular=forms is None)


VERBS: tuple[Verb, ...] = (
    _verb("hablar", "to speak"),
    _verb("comer", "to eat"),
    _verb("vivir", "to live"),
    _verb("viajar", "to travel"),
    _verb("aprender", "to learn"),
    _verb("escribir", "to write"),
    _verb("comprar", "to buy"),
    _verb("beber", "to drink"),
    _verb(
        "ser",
        "to be (identity)",
        {
            "present": ("soy", "eres", "es", "somos", "sois", "son"),
            "preterite": ("fui", "fuiste", "fue", "fuimos", "fuisteis", "fueron"),
            "imperfect": ("era", "eras", "era", "éramos", "erais", "eran"),
            "subjunctive": ("sea", "seas", "sea", "seamos", "seáis", "sean"),
        },
    ),
    _verb(
        "estar",
        "to be (state)",
        {
            "present": ("estoy", "estás", "está", "estamos", "estáis", "están"),
            "preterite": ("estuve", "estuviste", "estuvo", "estuvimos", "estuvisteis", "estuvieron"),
            "imperfect": ("estaba", "estabas", "estaba", "estábamos", "estabais", "estaban"),
            "subjunctive": ("esté", "estés", "esté", "estemos", "estéis", "estén"),
        },
    ),
    _verb(
        "ir",
        "to go",
        {
            "present": ("voy", "vas", "va", "vamos", "vais", "van"),
            "preterite": ("fui", "fuiste", "fue", "fuimos", "fuisteis", "fueron"),
            "imperfect": ("iba", "ibas", "iba", "íbamos", "ibais", "iban"),
            "subjunctive": ("vaya", "vayas", "vaya", "vayamos", "vayáis", "vayan"),
        },
    ),
    _verb(
        "tener",
        "to have",
        {
            "present": ("tengo", "tienes", "tiene", "tenemos", "tenéis", "tienen"),
            "preterite": ("tuve", "tuviste", "tuvo", "tuvimos", "tuvisteis", "tuvieron"),
            "imperfect": ("tenía", "tenías", "tenía", "teníamos", "teníais", "tenían"),
            "subjunctive": ("tenga", "tengas", "tenga", "tengamos", "tengáis", "tengan"),
        },
    ),
    _verb(
        "hacer",
        "to do, to make",
        {
            "present": ("hago", "haces", "hace", "hacemos", "hacéis", "hacen"),
            "preterite": ("hice", "hiciste", "hizo", "hicimos", "hicisteis", "hicieron"),
            "imperfect": ("hacía", "hacías", "hacía", "hacíamos", "hacíais", "hacían"),
            "subjunctive": ("haga", "hagas", "haga", "hagamos", "hagáis", "hagan"),
        },
    ),
    _verb(
        "poder",
        "to be able to",
        {
            "present": ("puedo", "puedes", "puede", "podemos", "podéis", "pueden"),
            "preterite": ("pude", "pudiste", "pudo", "pudimos", "pudisteis", "pudieron"),
            "imperfect": ("podía", "podías", "podía", "podíamos", "podíais", "podían"),
            "subjunctive": ("pueda", "puedas", "pueda", "podamos", "podáis", "puedan"),
        },
    ),
    _verb(
        "querer",
        "to want",
        {
            "present": ("quiero", "quieres", "quiere", "queremos", "queréis", "quieren"),
            "preterite": ("quise", "quisiste", "quiso", "quisimos", "quisisteis", "quisieron"),
            "imperfect": ("quería", "querías", "quería", "queríamos", "queríais", "querían"),
            "subjunctive": ("quiera", "quieras", "quiera", "queramos", "queráis", "quieran"),
        },
    ),
    _verb(
        "saber",
        "to know (facts)",
        {
            "present": ("sé", "sabes", "sabe", "sabemos", "sabéis", "saben"),
            "preterite": ("supe", "supiste", "supo", "supimos", "supisteis", "supieron"),
            "imperfect": ("sabía", "sabías", "sabía", "sabíamos", "sabíais", "sabían"),
            "subjunctive": ("sepa", "sepas", "sepa", "sepamos", "sepáis", "sepan"),
        },
    ),
    _verb(
        "decir",
        "to say, to tell",
        {
            "present": ("digo", "dices", "dice", "decimos", "decís", "dicen"),
            "preterite": ("dije", "dijiste", "dijo", "dijimos", "dijisteis", "dijeron"),
            "imperfect": ("decía", "decías", "decía", "decíamos", "decíais", "decían"),
            "subjunctive": ("diga", "digas", "diga", "digamos", "digáis", "digan"),
        },
    ),
    _verb(
        "venir",
        "to come",
        {
            "present": ("vengo", "vienes", "viene", "venimos", "venís", "vienen"),
            "preterite": ("vine", "viniste", "vino", "vinimos", "vinisteis", "vinieron"),
            "imperfect": ("venía", "venías", "venía", "veníamos", "veníais", "venían"),
            "subjunctive": ("venga", "vengas", "venga", "vengamos", "vengáis", "vengan"),
        },
    ),
    _verb(
        "ver",
        "to see",
        {
            "present": ("veo", "ves", "ve", "vemos", "veis", "ven"),
            "preterite": ("vi", "viste", "vio", "vimos", "visteis", "vieron"),
            "imperfect": ("veía", "veías", "veía", "veíamos", "veíais", "veían"),
            "subjunctive": ("vea", "veas", "vea", "veamos", "veáis", "vean"),
        },
    ),
    _verb(
        "dar",
        "to give",
        {
            "present": ("doy", "das", "da", "damos", "dais", "dan"),
            "preterite": ("di", "diste", "dio", "dimos", "disteis", "dieron"),
            "imperfect": ("daba", "dabas", "daba", "dábamos", "dabais", "daban"),
            "subjunctive": ("dé", "des", "dé", "demos", "deis", "den"),
        },
    ),
    _verb(
        "poner",
        "to put",
        {
            "present": ("pongo", "pones", "pone", "ponemos", "ponéis", "ponen"),
            "preterite": ("puse", "pusiste", "puso", "pusimos", "pusisteis", "pusieron"),
            "imperfect": ("ponía", "ponías", "ponía", "poníamos", "poníais", "ponían"),
            "subjunctive": ("ponga", "pongas", "ponga", "pongamos", "pongáis", "pongan"),
        },
    ),
    _verb(
        "dormir",
        "to sleep",
        {
            "present": ("duermo", "duermes", "duerme", "dormimos", "dormís", "duermen"),
            "preterite": ("dormí", "dormiste", "durmió", "dormimos", "dormisteis", "durmieron"),
            "imperfect": ("dormía", "dormías", "dormía", "dormíamos", "dormíais", "dormían"),
            "subjunctive": ("duerma", "duermas", "duerma", "durmamos", "durmáis", "duerman"),
        },
    ),
    _verb(
        "pedir",
        "to ask for",
        {
            "present": ("pido", "pides", "pide", "pedimos", "pedís", "piden"),
            "preterite": ("pedí", "pediste", "pidió", "pedimos", "pedisteis", "pidieron"),
            "imperfect": ("pedía", "pedías", "pedía", "pedíamos", "pedíais", "pedían"),
            "subjunctive": ("pida", "pidas", "pida", "pidamos", "pidáis", "pidan"),
        },
    ),
)


class Conjugator:
    def __init__(self, verbs: tuple[Verb, ...] = VERBS) -> None:
        self.verbs = {verb.infinitive: verb for verb in verbs}

    def forms(self, infinitive: str, tense: str) -> tuple[str, ...]:
        verb = self.verbs.get(infinitive)
        if verb is None:
            raise KeyError(f"unknown verb: {infinitive}")
        if tense not in TENSES:
            raise KeyError(f"unknown tense: {tense}")
        if tense in verb.forms:
            return tuple(verb.forms[tense])
        endings = REGULAR_ENDINGS.get(verb.ending)
        if endings is None:
            raise ValueError(f"{infinitive} does not end in -ar, -er or -ir")
        stem = infinitive[:-2]
        return tuple(stem + ending for ending in endings[tense])

    def conjugate(self, infinitive: str, tense: str, pronoun: str) -> str:
        if pronoun not in PRONOUNS:
            raise KeyError(f"unknown pronoun: {pronoun}")
        return self.forms(infinitive, tense)[PRONOUNS.index(pronoun)]

    def question(
        self,
        tense: str = "present",
        pronoun: str | None = None,
        pattern: str = "all",
        rng: random.Random | None = None,
    ) -> dict:
        rng = rng or random.Random()
        pool = [verb for verb in self.verbs.values() if pattern == "all" or (pattern == "regular") == verb.regular]
        if pattern not in ("all", "regular", "irregular"):
            raise ValueError("pattern must be all, regular or irregular")
        if not pool:
            raise ValueError("no verbs match that filter")
        verb = rng.choice(pool)
        chosen_tense = tense if tense in TENSES else "present"
        chosen_pronoun = pronoun or rng.choice(PRONOUNS)
        return {
            "infinitive": verb.infinitive,
            "meaning": verb.meaning,
            "tense": chosen_tense,
            "tense_label": TENSES[chosen_tense],
            "pronoun": chosen_pronoun,
            "answer": self.conjugate(verb.infinitive, chosen_tense, chosen_pronoun),
            "regular": verb.regular,
        }


def check_conjugation(answer: str, question: dict) -> dict:
    """Check an answer and keep accented tense pairs apart."""
    expected = question["answer"]
    exact = check_answer(answer, [expected], allow_missing_accent=False)
    if exact["ok"]:
        return {"ok": True, "accent_only": False, "expected": expected, "message": "Correct."}
    loose = check_answer(answer, [expected])
    if loose["ok"] and loose["accent_only"]:
        return {
            "ok": False,
            "accent_only": True,
            "expected": expected,
            "message": f"The accents matter here. Standard spelling: {expected}",
        }
    return {"ok": False, "accent_only": False, "expected": expected, "message": f"Not quite. Answer: {expected}"}


__all__ = ["Conjugator", "PRONOUNS", "TENSES", "VERBS", "Verb", "check_conjugation"]
