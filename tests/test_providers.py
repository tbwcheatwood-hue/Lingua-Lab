"""Provider protocols, connection checks, structured replies and bad answers."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from engine import tutor
from engine.net import TutorError, origin
from engine.providers import (
    ENGINES,
    ProviderConfig,
    chat,
    chat_structured,
    models,
    test_connection as connection_check,
)
from engine.schema import SchemaError, validate


class Handler(BaseHTTPRequestHandler):
    mode = "json"

    def log_message(self, *args):
        pass

    def send(self, payload, code=200):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.requests.append((self.command, self.path, dict(self.headers)))
        if self.path == "/v1/models":
            self.send({"data": [{"id": "local-spanish"}, {"id": "cloud:cloud"}]})
        elif self.path == "/api/tags":
            self.send({"models": [{"model": "local-multilingual:4b"}, {"name": "nope:cloud"}]})
        else:
            self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.command, self.path, body, dict(self.headers)))
        if self.server.mode == "schema-rejected" and "response_format" in body:
            self.send({"error": "response_format is not supported"}, 400)
            return
        if self.server.mode == "invalid":
            self.send({"unexpected": True})
            return
        content = json.dumps(
            {"reply": "¿Quieres un café?", "coaching_note": "Idea: use quiero.", "target_phrases": ["un café"]},
            ensure_ascii=False,
        )
        if self.server.mode == "schema-rejected":
            content = "¿Quieres un café? (plain reply)"
        if self.server.mode == "broken-json":
            content = "{not valid json"
        if self.path == "/api/chat":
            self.send({"message": {"content": content}})
        else:
            self.send({"choices": [{"message": {"content": content}}]})


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.requests = []
    httpd.mode = "json"
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    yield httpd, f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()
    worker.join()


def test_every_provider_uses_its_own_protocol(server):
    httpd, base = server
    assert models("LM Studio", base) == ["local-spanish"]
    assert models("Ollama", base) == ["local-multilingual:4b"]
    assert models("OpenAI-compatible", base) == ["local-spanish"]
    assert tuple(ENGINES) == ("LM Studio", "Ollama", "OpenAI-compatible")


def test_chat_payloads_and_the_optional_token(server):
    httpd, base = server
    for name, tag, path in (
        ("LM Studio", "local-spanish", "/v1/chat/completions"),
        ("Ollama", "local-multilingual:4b", "/api/chat"),
        ("OpenAI-compatible", "local-spanish", "/v1/chat/completions"),
    ):
        reply = chat(name, base, "test-token", tag, "You are a tutor.", [("user", "¡Hola!")])
        assert "¿Quieres" in reply
        method, requested, body, _headers = httpd.requests[-1]
        assert method == "POST" and requested == path
        assert body["stream"] is False
        assert body["messages"][-1]["content"] == "¡Hola!"
        assert "Authorization" not in body
    # The token travels only in the Authorization header of the request.
    headers = [entry[3].get("Authorization") for entry in httpd.requests if entry[0] == "POST"]
    assert headers and all(value == "Bearer test-token" for value in headers)


def test_cloud_models_are_refused(server):
    httpd, base = server
    with pytest.raises(TutorError) as error:
        chat("Ollama", base, "", "qwen:cloud", "system", [("user", "hola")])
    assert "cloud model" in str(error.value)
    assert not any(entry[0] == "POST" for entry in httpd.requests)


def test_origin_rules():
    assert origin("http://localhost:1234/v1/") == "http://127.0.0.1:1234"
    assert origin("http://[::1]:11434") == "http://[::1]:11434"
    assert origin("http://192.168.1.9:1234") == "http://192.168.1.9:1234"
    for bad in ("https://example.com:1234", "http://1.1.1.1:1234", "http://127.0.0.1:1234/path", "http://a:b@127.0.0.1:1234"):
        with pytest.raises(TutorError):
            origin(bad)


def test_connection_check_separates_server_from_model(server):
    httpd, base = server
    answered = connection_check("OpenAI-compatible", base, "", "local-spanish")
    assert answered.reachable and answered.answered
    assert "answered" in answered.message

    missing = connection_check("OpenAI-compatible", base, "", "not-listed")
    assert missing.reachable and not missing.answered
    assert "not in its model list" in missing.message

    no_model = connection_check("OpenAI-compatible", base, "")
    assert no_model.reachable and not no_model.answered

    unreachable = connection_check("LM Studio", "http://127.0.0.1:1", "", "x")
    assert not unreachable.reachable
    assert "not reachable" in unreachable.message


def test_invalid_model_reply_is_a_tutor_error(server):
    httpd, base = server
    httpd.mode = "invalid"
    with pytest.raises(TutorError):
        chat("LM Studio", base, "", "local-spanish", "system", [("user", "hola")])


def test_structured_reply_is_validated(server):
    httpd, base = server
    data, text = chat_structured(
        "OpenAI-compatible", base, "", "local-spanish", "system", [("user", "hola")], tutor.ROLEPLAY_SCHEMA
    )
    assert data["reply"].startswith("¿Quieres")
    assert "coaching_note" in data
    method, path, body, _headers = httpd.requests[-1]
    assert body["response_format"]["json_schema"]["name"] == "lingua_reply"


def test_off_schema_reply_falls_back_to_readable_text(server):
    httpd, base = server
    httpd.mode = "broken-json"
    data, text = chat_structured(
        "OpenAI-compatible", base, "", "local-spanish", "system", [("user", "hola")], tutor.ROLEPLAY_SCHEMA
    )
    assert data is None
    assert text == "{not valid json", "a broken JSON reply is shown as plain text"

    httpd.mode = "schema-rejected"
    data, text = chat_structured(
        "OpenAI-compatible", base, "", "local-spanish", "system", [("user", "hola")], tutor.ROLEPLAY_SCHEMA
    )
    assert data is None
    assert "plain reply" in text

    # A well-formed object with the wrong shape becomes readable lines.
    assert "coaching_note" not in str(data)


def test_schema_validator_rejects_the_wrong_shape():
    with pytest.raises(SchemaError):
        validate({"reply": 1}, tutor.ROLEPLAY_SCHEMA)
    with pytest.raises(SchemaError):
        validate({"reply": "hi", "coaching_note": "ok", "extra": True}, tutor.ROLEPLAY_SCHEMA)
    validate({"reply": "hi", "coaching_note": "", "target_phrases": ["hola"]}, tutor.ROLEPLAY_SCHEMA)


def test_tutor_display_and_spoken_part():
    reply = tutor.TutorReply(
        kind="roleplay",
        text="raw",
        data={"reply": "Hola.", "coaching_note": "Say hola.", "target_phrases": ["hola"]},
    )
    assert "Coach: Say hola." in reply.display()
    assert "Useful: hola" in reply.display()
    correction = tutor.TutorReply(
        kind="correction", text="raw", data={"corrected": "Voy al café.", "explanations": ["a", "b"], "example": "Voy."}
    )
    assert "Corrected:" in correction.display() and "1. a" in correction.display()


def test_config_never_shows_the_token():
    config = ProviderConfig(kind="Ollama", base="http://127.0.0.1:11434", token="super-secret")
    assert "super-secret" not in repr(config)
