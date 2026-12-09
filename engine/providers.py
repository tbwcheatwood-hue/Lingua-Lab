"""Native LM Studio and Ollama adapters.

Provider settings are explicit: the user chooses the address, and only loopback
or private LAN addresses are accepted. Cloud model tags are rejected before a
request is sent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from engine.net import TutorError, request

ENGINES = {
    "LM Studio": ("http://127.0.0.1:1234", "/v1/models", "/v1/chat/completions"),
    "Ollama": ("http://127.0.0.1:11434", "/api/tags", "/api/chat"),
}
MAX_MODEL_NAME = 240
MAX_HISTORY = 12
MAX_MESSAGE = 5000


@dataclass
class ProviderConfig:
    """A provider connection. The token is never written to disk."""

    kind: str
    base: str
    model: str = ""
    token: str = field(default="", repr=False)


def is_cloud_tag(name: str) -> bool:
    return bool(re.search(r"(?i)(?:[:/-]cloud)(?:$|[:/.-])", name))


def _check_model(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_MODEL_NAME:
        raise TutorError("Pick a model or enter its exact name in Connection.")
    if is_cloud_tag(name):
        raise TutorError(
            "This looks like a cloud model. Choose a model installed on your machine or trusted LAN server."
        )
    return name


class Provider:
    """Base adapter. Subclasses describe one protocol."""

    name = "provider"
    default_base = ""
    models_path = ""
    chat_path = ""
    models_field = "data"

    def config(self, base: str, token: str = "", model: str = "") -> ProviderConfig:
        return ProviderConfig(kind=self.name, base=base.strip() or self.default_base, model=model, token=token)

    def list_models(self, cfg: ProviderConfig) -> list[str]:
        reply = request(cfg.base, self.models_path, cfg.token)
        items = reply.get(self.models_field) if isinstance(reply, dict) else None
        if not isinstance(items, list):
            raise TutorError("That address didn’t return the selected provider’s model list.")
        names = []
        for item in items[:250]:
            if not isinstance(item, dict):
                continue
            name = self._model_name(item)
            if isinstance(name, str) and name and len(name) <= MAX_MODEL_NAME and not is_cloud_tag(name):
                names.append(name)
        return sorted(set(names), key=str.casefold)

    def _model_name(self, item: dict) -> object:
        return item.get("id")

    def build_payload(self, model: str, system: str, history) -> dict:
        messages = [{"role": "system", "content": system}] + [
            {"role": role, "content": value[:MAX_MESSAGE]}
            for role, value in list(history)[-MAX_HISTORY:]
            if role in ("user", "assistant")
        ]
        return {"model": model, "messages": messages, "stream": False}

    def extract(self, reply) -> str:
        raise NotImplementedError

    def chat(self, cfg: ProviderConfig, system: str, history) -> str:
        model = _check_model(cfg.model)
        payload = self.build_payload(model, system, history)
        self.tune_payload(payload)
        reply = request(cfg.base, self.chat_path, cfg.token, payload)
        try:
            content = self.extract(reply)
        except (KeyError, TypeError, IndexError):
            content = None
        if isinstance(content, str):
            content = re.sub(r" thinking.*?</think>", "", content, flags=re.S).split(" thinking", 1)[0].strip()
            if content:
                return content
        raise TutorError(
            "The model returned no tutor reply. Try a chat/instruct model or one that answers without extended reasoning."
        )

    def tune_payload(self, payload: dict) -> None:
        """Provider-specific sampling defaults."""


class LMStudioProvider(Provider):
    name = "LM Studio"
    default_base, models_path, chat_path = ENGINES[name]

    def tune_payload(self, payload: dict) -> None:
        payload.update(max_tokens=768, temperature=0.5)

    def extract(self, reply) -> str:
        return reply["choices"][0]["message"]["content"]


class OllamaProvider(Provider):
    name = "Ollama"
    default_base, models_path, chat_path = ENGINES[name]
    models_field = "models"

    def _model_name(self, item: dict) -> object:
        return item.get("model") or item.get("name")

    def tune_payload(self, payload: dict) -> None:
        payload["options"] = {"num_predict": 768, "temperature": 0.5}

    def extract(self, reply) -> str:
        return reply["message"]["content"]


PROVIDERS: dict[str, Provider] = {p.name: p for p in (LMStudioProvider(), OllamaProvider())}
DEFAULT_ENGINE = next(iter(PROVIDERS))


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name]
    except KeyError:
        raise TutorError("Choose LM Studio, Ollama, or an OpenAI-compatible server.") from None


def config_for(name: str, base: str = "", token: str = "", model: str = "") -> ProviderConfig:
    return get_provider(name).config(base, token, model)


# ---- v0.1 function API, kept for callers and tests -------------------------


def models(engine: str, base: str, token: str = "") -> list[str]:
    return get_provider(engine).list_models(config_for(engine, base, token))


def chat(engine, base, token, model, system, history) -> str:
    return get_provider(engine).chat(config_for(engine, base, token, model), system, history)
