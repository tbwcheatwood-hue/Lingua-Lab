"""Phoneme-level comparison of a spoken answer with the target phrase.

When ``espeak-ng`` is installed the two texts are phonemized to IPA and the
phoneme strings are aligned. Without it the scorer falls back to a word match.
The result is a *phoneme match*, not a measured pronunciation score: it shows
which sounds the recognizer missed, without pretending to grade an accent.
"""
from __future__ import annotations

import difflib
import shutil
import subprocess
from dataclasses import dataclass

from core.textnorm import compare_words
from engine.speech import ESPEAK_VOICES

STRESS = "ˈˌːˑ.-"


@dataclass(frozen=True)
class PhonemeScore:
    ok: bool
    method: str
    matched: int
    total: int
    target: str = ""
    heard: str = ""
    missing: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    message: str = ""

    @property
    def accuracy(self) -> float:
        return self.matched / self.total if self.total else 0.0


def _phonemes(raw: str) -> list[str]:
    clean = "".join(char for char in raw if char not in STRESS and not char.isspace())
    return list(clean)


class PhonemeScorer:
    def __init__(self, runner=subprocess.run, which=shutil.which) -> None:
        self.runner = runner
        self.which = which

    def voice(self, locale: str) -> str:
        code = (locale or "en").split("-")[0]
        return ESPEAK_VOICES.get(locale, ESPEAK_VOICES.get(code, "en"))

    def available(self) -> bool:
        return bool(self.which("espeak-ng") or self.which("espeak"))

    def phonemize(self, text: str, locale: str = "") -> str | None:
        binary = self.which("espeak-ng") or self.which("espeak")
        if not binary or not text.strip():
            return None
        try:
            result = self.runner(
                [binary, "-q", "--ipa", "-v", self.voice(locale), text[:400]],
                capture_output=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if getattr(result, "returncode", 1) != 0:
            return None
        return (result.stdout or b"").decode("utf-8", "replace").strip()

    def score(self, target: str, heard: str, locale: str = "") -> PhonemeScore:
        target = " ".join((target or "").split())
        heard = " ".join((heard or "").split())
        if not target or not heard:
            return PhonemeScore(False, "none", 0, 0, message="There is nothing to compare yet.")
        target_ipa = self.phonemize(target, locale)
        heard_ipa = self.phonemize(heard, locale)
        if target_ipa and heard_ipa:
            wanted, got = _phonemes(target_ipa), _phonemes(heard_ipa)
            matcher = difflib.SequenceMatcher(a=wanted, b=got, autojunk=False)
            matched = sum(block.size for block in matcher.get_matching_blocks())
            missing: list[str] = []
            extra: list[str] = []
            for tag, a0, a1, b0, b1 in matcher.get_opcodes():
                if tag in ("replace", "delete"):
                    missing.append("".join(wanted[a0:a1]))
                if tag in ("replace", "insert"):
                    extra.append("".join(got[b0:b1]))
            total = len(wanted)
            ok = matched >= max(1, int(total * 0.7))
            return PhonemeScore(
                ok=ok,
                method="espeak-ng IPA phonemes",
                matched=matched,
                total=total,
                target=target_ipa,
                heard=heard_ipa,
                missing=tuple(item for item in missing if item),
                extra=tuple(item for item in extra if item),
                message=(
                    f"{matched} of {total} phonemes matched. "
                    f"Target /{target_ipa}/, heard /{heard_ipa}/. "
                    "This is a phoneme match from your recognizer, not a pronunciation grade."
                ),
            )
        comparison = compare_words(target, heard)
        return PhonemeScore(
            ok=comparison["ratio"] >= 0.6,
            method="word match (espeak-ng is not installed)",
            matched=comparison["matched"],
            total=comparison["total"],
            missing=tuple(comparison["missing"]),
            extra=tuple(comparison["extra"]),
            message=(
                f"{comparison['matched']} of {comparison['total']} words matched. "
                "Install espeak-ng for a phoneme comparison."
            ),
        )


__all__ = ["PhonemeScore", "PhonemeScorer"]
