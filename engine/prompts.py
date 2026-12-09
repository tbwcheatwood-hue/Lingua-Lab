"""Prompt text for the three tutor modes."""
from __future__ import annotations

MODES = ("Conversation", "Role-play", "Correct my writing")
LEVELS = (
    "A1 · Beginner",
    "A2 · Elementary",
    "B1 · Intermediate",
    "B2 · Upper intermediate",
    "C1 · Advanced",
    "C2 · Proficient",
)
SCENARIOS = (
    "Order at a café",
    "Travel plans",
    "Casual chat",
    "Check into a hotel",
    "Ask for directions",
    "Meet someone new",
    "Shop at a market",
)


def instruction(language: str, level: str, mode: str, scenario: str) -> str:
    intro = (
        f"You are Lingua Lab, a patient language tutor. Target language: {language}. "
        f"CEFR level: {level}. Use concise plain text, without Markdown headings. "
        "Adapt vocabulary and grammar to the level. Use the appropriate script and "
        "dialect, and explain corrections in English. Do not invent mistakes or claim "
        "only one wording is correct when other variants are valid. "
    )
    if mode == "Correct my writing":
        return intro + "Give a natural corrected version, up to three concrete explanations, and one short practice example."
    if mode == "Role-play":
        return intro + (
            f"Stay in character in this practice scenario: {scenario}. Reply in the target "
            "language and ask only one question. If useful, put one brief coaching note underneath."
        )
    return intro + (
        "Reply in the target language, and ask one short follow-up question. For beginners "
        "add a short English gloss when helpful. Give at most one gentle correction per turn."
    )
