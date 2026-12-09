"""Answer checking and transcription comparison.

Normalisation is deliberately conservative: case, surrounding whitespace and
punctuation are ignored, but letters and their accents are kept. Missing
accents can be accepted on request, except where two cards in the same deck
differ only by their accents, as Spanish sí and si do.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

PUNCTUATION = ".,!?;:¡¿…\"'«»“”‘’()[]{}–—-"


def normalize(text: str) -> str:
    """NFKC, case-folded, punctuation removed, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.casefold().translate({ord(char): None for char in PUNCTUATION})
    text = re.sub(r"[\u3000\u00a0]", " ", text)
    return " ".join(text.split())


def fold_accents(text: str) -> str:
    """Remove combining marks so an answer without accents can be compared."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return normalize(stripped)


def tokens(text: str) -> list[str]:
    return [token for token in normalize(text).split(" ") if token]


def confusable_answers(answers) -> set[str]:
    """Normalised answers that must not ignore accents.

    A card is confusable when another card in the same deck has the same
    accent-free spelling but a different accented spelling, e.g. sí and si.
    """
    folded: dict[str, set[str]] = {}
    for answer in answers:
        folded.setdefault(fold_accents(answer), set()).add(normalize(answer))
    return {key for key, variants in folded.items() if len(variants) > 1}


def accepted_answers(back: str, accept=()) -> list[str]:
    values = [back, *accept]
    return [value for value in values if normalize(value)]


def check_answer(answer: str, expected: list[str], *, allow_missing_accent: bool = True, confusable: set[str] | None = None) -> dict:
    """Compare a typed answer with the accepted answers.

    Returns ``{"ok", "exact", "accent_only", "standard"}``. ``accent_only`` is
    true when the answer is accepted but did not use the standard accents.
    """
    typed = normalize(answer)
    if not typed:
        return {"ok": False, "exact": False, "accent_only": False, "standard": expected[0] if expected else ""}
    for value in expected:
        if typed == normalize(value):
            return {"ok": True, "exact": True, "accent_only": False, "standard": value}
    if allow_missing_accent:
        typed_folded = fold_accents(answer)
        confusable = confusable or set()
        if typed_folded not in confusable:
            for value in expected:
                if typed_folded == fold_accents(value):
                    return {"ok": True, "exact": False, "accent_only": True, "standard": value}
    return {"ok": False, "exact": False, "accent_only": False, "standard": expected[0] if expected else ""}


def cloze_prompt(card) -> tuple[str, str]:
    """Build a cloze prompt and its answer from a card.

    An explicit ``cloze`` on the card wins; it contains ``___`` where the answer
    belongs. Otherwise the last word of the target phrase is blanked, and a
    single-word phrase is asked as a whole.
    """
    if getattr(card, "cloze", None) and "___" in card.cloze:
        prompt, answer = card.cloze.split("___", 1)
        return f"{prompt}___", answer.strip() or card.back
    words = card.back.split()
    if len(words) < 2:
        return card.front, card.back
    return f"{card.front}: " + " ".join([*words[:-1], "___"]), words[-1]


def compare_words(target: str, heard: str) -> dict:
    """Compare a spoken/typed answer with the target word by word.

    This is a transcription match, not a pronunciation score.
    """
    target_words = tokens(target)
    heard_words = tokens(heard)
    # Recognizers often leave accents out; compare accent-free but show the
    # standard spelling the target uses.
    wanted = [fold_accents(word) for word in target_words]
    got = [fold_accents(word) for word in heard_words]
    matcher = difflib.SequenceMatcher(a=wanted, b=got, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    missing: list[str] = []
    extra: list[str] = []
    for tag, a_start, a_end, b_start, b_end in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            missing.extend(target_words[a_start:a_end])
        if tag in ("replace", "insert"):
            extra.extend(heard_words[b_start:b_end])
    return {
        "target": target_words,
        "heard": heard_words,
        "matched": matched,
        "total": len(wanted),
        "missing": missing,
        "extra": extra,
        "ratio": matched / len(wanted) if wanted else 0.0,
    }


def comparison_text(comparison: dict) -> str:
    parts = [f"Heard: {' '.join(comparison['heard']) or '(nothing)'}"]
    if comparison["missing"]:
        parts.append("Not heard: " + " ".join(comparison["missing"]))
    if comparison["extra"]:
        parts.append("Extra words: " + " ".join(comparison["extra"]))
    parts.append(
        f"{comparison['matched']} of {comparison['total']} words matched "
        "(transcription match, not a pronunciation score)"
    )
    return " · ".join(parts)


__all__ = [
    "accepted_answers",
    "check_answer",
    "cloze_prompt",
    "compare_words",
    "comparison_text",
    "confusable_answers",
    "fold_accents",
    "normalize",
    "tokens",
]
