"""Structured tutor replies for role-play, writing corrections and lookup.

Every request asks for JSON that matches a schema. The reply is validated; if
the model does not follow the schema, the readable text is returned instead so
the learner always gets an answer.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from engine.prompts import instruction
from engine.providers import chat, chat_structured

ROLEPLAY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reply", "coaching_note"],
    "properties": {
        "reply": {"type": "string"},
        "coaching_note": {"type": "string"},
        "target_phrases": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
}

CORRECTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["corrected", "explanations"],
    "properties": {
        "corrected": {"type": "string"},
        "explanations": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "example": {"type": "string"},
    },
}

BREAKDOWN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["term", "meaning"],
    "properties": {
        "term": {"type": "string"},
        "meaning": {"type": "string"},
        "grammar": {"type": "string"},
        "example": {"type": "string"},
        "example_translation": {"type": "string"},
    },
}


@dataclass
class TutorReply:
    kind: str
    text: str
    data: dict | None = None
    structured: bool = False
    warnings: list[str] = field(default_factory=list)

    def display(self) -> str:
        """Readable text for the transcript."""
        if not self.data:
            return self.text
        if self.kind == "roleplay":
            parts = [self.data.get("reply", "")]
            note = self.data.get("coaching_note", "").strip()
            if note:
                parts.append(f"\nCoach: {note}")
            phrases = self.data.get("target_phrases") or []
            if phrases:
                parts.append("\nUseful: " + " · ".join(phrases))
            return "\n".join(part for part in parts if part)
        if self.kind == "correction":
            parts = ["Corrected:", self.data.get("corrected", "")]
            explanations = self.data.get("explanations") or []
            if explanations:
                parts.append("")
                parts.extend(f"{index}. {item}" for index, item in enumerate(explanations, start=1))
            example = self.data.get("example", "").strip()
            if example:
                parts.append(f"\nPractice: {example}")
            return "\n".join(parts)
        if self.kind == "breakdown":
            data = self.data
            parts = [f"{data.get('term', '')} — {data.get('meaning', '')}"]
            if data.get("grammar"):
                parts.append(f"Grammar: {data['grammar']}")
            if data.get("example"):
                parts.append(f"Example: {data['example']}")
            if data.get("example_translation"):
                parts.append(f"     {data['example_translation']}")
            return "\n".join(parts)
        return self.text


def _schema_text(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False)


def roleplay_system(language: str, level: str, scenario: str) -> tuple[str, dict]:
    base = instruction(language, level, "Role-play", scenario)
    system = (
        base
        + " Answer with JSON only, no prose around it, matching this schema: "
        + _schema_text(ROLEPLAY_SCHEMA)
        + " Put your in-character line in reply, one short coaching note in English in coaching_note,"
        " and up to three useful target-language phrases in target_phrases."
    )
    return system, ROLEPLAY_SCHEMA


def correction_system(language: str, level: str) -> tuple[str, dict]:
    base = instruction(language, level, "Correct my writing", "")
    system = (
        base
        + " Answer with JSON only, no prose around it, matching this schema: "
        + _schema_text(CORRECTION_SCHEMA)
        + " Put the natural rewrite in corrected, at most three short explanations in English in"
        " explanations, and one short practice example in example."
    )
    return system, CORRECTION_SCHEMA


def breakdown_system(language: str, level: str) -> tuple[str, dict]:
    base = instruction(language, level, "Conversation", "")
    system = (
        base
        + f" The learner selected a word or phrase in {language}. Explain it in English as used in the"
        " conversation. Answer with JSON only, no prose around it, matching this schema: "
        + _schema_text(BREAKDOWN_SCHEMA)
        + " Do not claim certainty you do not have; leave grammar or example empty when not useful."
    )
    return system, BREAKDOWN_SCHEMA


def ask(kind, engine, base, token, model, language, level, scenario, history) -> TutorReply:
    """Ask the tutor for one structured reply of ``kind``."""
    if kind == "roleplay":
        system, schema = roleplay_system(language, level, scenario)
    elif kind == "correction":
        system, schema = correction_system(language, level)
    else:
        raise ValueError(f"unknown tutor reply kind: {kind}")
    data, text = chat_structured(engine, base, token, model, system, history, schema)
    return TutorReply(kind=kind, text=text, data=data, structured=data is not None)


def correct(engine, base, token, model, language, level, text) -> TutorReply:
    system, schema = correction_system(language, level)
    data, raw = chat_structured(engine, base, token, model, system, [("user", text)], schema)
    return TutorReply(kind="correction", text=raw, data=data, structured=data is not None)


def breakdown(engine, base, token, model, language, level, phrase, context: str = "") -> TutorReply:
    system, schema = breakdown_system(language, level)
    prompt = f"Selected text: {phrase}"
    if context:
        prompt += f"\nConversation context:\n{context[:3000]}"
    data, raw = chat_structured(engine, base, token, model, system, [("user", prompt)], schema)
    return TutorReply(kind="breakdown", text=raw, data=data, structured=data is not None)


def plain_reply(engine, base, token, model, language, level, mode, scenario, history) -> TutorReply:
    system = instruction(language, level, mode, scenario)
    return TutorReply(kind="plain", text=chat(engine, base, token, model, system, history))


__all__ = [
    "BREAKDOWN_SCHEMA",
    "CORRECTION_SCHEMA",
    "ROLEPLAY_SCHEMA",
    "TutorReply",
    "ask",
    "breakdown",
    "breakdown_system",
    "correct",
    "correction_system",
    "plain_reply",
    "roleplay_system",
]
