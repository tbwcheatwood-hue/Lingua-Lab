"""Local model adapters: LM Studio, Ollama and OpenAI-compatible servers.

Provider settings are explicit: the user chooses the address, and only loopback
or private LAN addresses are accepted. Cloud model tags are rejected before a
request is sent. Structured replies are validated before the window uses them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from engine.net import TutorError, request
from engine.schema import SchemaError, validate

ENGINES = {
    "LM Studio": ("http://127.0.0.1:1234", "/v1/models", "/v1/chat/completions"),
    "Ollama": ("http://127.0.0.1:11434", "/api/tags", "/api/chat"),
    "OpenAI-compatible": ("http://127.0.0.1:8080", "/v1/models", "/v1/chat/completions"),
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


@dataclass
class ConnectionCheck:
    """The result of a two-step connection test."""

    provider: str
    base: str
    model: str
    reachable: bool = False
    answered: bool = False
    models: tuple = ()
    message: str = ""
    detail: str = ""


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


def _clean(content: str) -> str:
    """Drop an optional reasoning block without touching normal prose.

    Models emit either ``<think>...</think>`` or the two-token form
    `` thinking... response``. Only those delimiters are removed, so a normal
    sentence such as "I think this helps" stays intact.
    """
    content = re.sub(
        r"<(think|thinking)\b[^>]*>[\s\S]*?</\1>",
        "",
        content,
        flags=re.I,
    )
    # An unclosed thinking tag can appear when a reply is cut short. Keep the
    # visible answer only; never split on a bare word "think".
    content = re.sub(r"<(think|thinking)\b[^>]*>[\s\S]*$", "", content, flags=re.I)
    # Some local templates use the bare two-token form on their own lines.
    # Require both markers and a line start, so normal prose is not touched.
    content = re.sub(
        r"(?:^|\n)\s*think\b[\s\S]*?\bresponse\b\s*",
        "",
        content,
        flags=re.I,
    )
    return content.strip()


def _parse_json(text: str) -> dict | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _readable(data: dict) -> str:
    """Flatten an off-schema reply into readable lines."""
    parts = []
    for value in data.values():
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
        elif isinstance(value, list):
            parts.extend(str(item).strip() for item in value if str(item).strip())
    return "\n".join(parts)


class Provider:
    """Base adapter. Subclasses describe one protocol."""

    name = "provider"
    default_base = ""
    models_path = ""
    chat_path = ""
    models_field = "data"
    supports_schema = True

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

    def tune_payload(self, payload: dict) -> None:
        """Provider-specific sampling defaults."""

    def apply_schema(self, payload: dict, schema: dict) -> None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "lingua_reply", "strict": True, "schema": schema},
        }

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
            content = _clean(content)
            if content:
                return content
        raise TutorError(
            "The model returned no tutor reply. Try a chat/instruct model or one that answers without extended reasoning."
        )

    def chat_structured(self, cfg: ProviderConfig, system: str, history, schema: dict) -> tuple[dict | None, str]:
        """Ask for schema output, validate it, and fall back to readable text.

        Returns ``(data, text)``. ``data`` is ``None`` when the model did not
        follow the schema; the text is still usable in that case.
        """
        model = _check_model(cfg.model)
        payload = self.build_payload(model, system, history)
        self.tune_payload(payload)
        if self.supports_schema:
            self.apply_schema(payload, schema)
        try:
            reply = request(cfg.base, self.chat_path, cfg.token, payload)
        except TutorError as exc:
            text = str(exc)
            if self.supports_schema and ("HTTP 400" in text or "HTTP 422" in text):
                # The server rejected the schema: ask again as plain text.
                return None, self.chat(cfg, system, history)
            raise
        try:
            content = self.extract(reply)
        except (KeyError, TypeError, IndexError):
            content = None
        if not isinstance(content, str) or not content.strip():
            raise TutorError("The model returned no tutor reply.")
        content = _clean(content)
        data = _parse_json(content)
        if data is not None:
            try:
                validate(data, schema)
            except SchemaError:
                readable = _readable(data)
                return None, readable or content
            else:
                return data, content
        return None, content


class OpenAIProvider(Provider):
    """The OpenAI chat-completions shape used by LM Studio and compatible servers."""

    def tune_payload(self, payload: dict) -> None:
        payload.update(max_tokens=768, temperature=0.5)

    def extract(self, reply) -> str:
        return reply["choices"][0]["message"]["content"]


class LMStudioProvider(OpenAIProvider):
    name = "LM Studio"
    default_base, models_path, chat_path = ENGINES[name]


class OpenAICompatibleProvider(OpenAIProvider):
    """Any local server with /v1/models and /v1/chat/completions."""

    name = "OpenAI-compatible"
    default_base, models_path, chat_path = ENGINES[name]


class OllamaProvider(Provider):
    name = "Ollama"
    default_base, models_path, chat_path = ENGINES[name]
    models_field = "models"

    def _model_name(self, item: dict) -> object:
        return item.get("model") or item.get("name")

    def tune_payload(self, payload: dict) -> None:
        payload["options"] = {"num_predict": 768, "temperature": 0.5}

    def apply_schema(self, payload: dict, schema: dict) -> None:
        payload["format"] = schema

    def extract(self, reply) -> str:
        return reply["message"]["content"]


PROVIDERS: dict[str, Provider] = {
    provider.name: provider for provider in (LMStudioProvider(), OllamaProvider(), OpenAICompatibleProvider())
}
DEFAULT_ENGINE = next(iter(PROVIDERS))


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name]
    except KeyError:
        raise TutorError("Choose LM Studio, Ollama, or an OpenAI-compatible server.") from None


def config_for(name: str, base: str = "", token: str = "", model: str = "") -> ProviderConfig:
    return get_provider(name).config(base, token, model)


# ---- connection testing ----------------------------------------------------


def test_connection(engine: str, base: str, token: str = "", model: str = "") -> ConnectionCheck:
    """Distinguish "server reachable" from "the selected model can answer"."""
    provider = get_provider(engine)
    cfg = config_for(engine, base, token, model)
    check = ConnectionCheck(provider=engine, base=cfg.base, model=model.strip())
    try:
        names = provider.list_models(cfg)
    except TutorError as exc:
        check.message = f"Server not reachable: {exc}"
        return check
    check.reachable = True
    check.models = tuple(names)
    if not names:
        check.message = "Server reachable, but it listed no models. Install or start a model in the provider."
        return check
    if not check.model:
        check.message = f"Server reachable with {len(names)} model(s). Choose a model to test a reply."
        return check
    if check.model not in names:
        check.message = f"Server reachable, but “{check.model}” is not in its model list. Refresh and choose again."
        return check
    try:
        text = provider.chat(cfg, "Reply with the single word OK. Do not add anything else.", [("user", "ping")])
    except TutorError as exc:
        check.message = f"Server reachable, but “{check.model}” did not answer: {exc}"
        check.detail = str(exc)
        return check
    check.answered = bool(text.strip())
    if check.answered:
        check.message = f"Server reachable and “{check.model}” answered."
    else:
        check.message = f"Server reachable, but “{check.model}” returned an empty reply."
    return check


# ---- v0.1 function API, kept for callers and tests -------------------------


def models(engine: str, base: str, token: str = "") -> list[str]:
    return get_provider(engine).list_models(config_for(engine, base, token))


def chat(engine, base, token, model, system, history) -> str:
    return get_provider(engine).chat(config_for(engine, base, token, model), system, history)


def chat_structured(engine, base, token, model, system, history, schema) -> tuple[dict | None, str]:
    return get_provider(engine).chat_structured(config_for(engine, base, token, model), system, history, schema)


__all__ = [
    "DEFAULT_ENGINE",
    "ENGINES",
    "ConnectionCheck",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "PROVIDERS",
    "Provider",
    "ProviderConfig",
    "chat",
    "chat_structured",
    "config_for",
    "get_provider",
    "is_cloud_tag",
    "models",
    "test_connection",
]
