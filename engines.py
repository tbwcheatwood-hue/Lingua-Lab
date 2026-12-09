"""Bounded, explicitly user-configured local model connections."""
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from urllib.error import HTTPError, URLError
import ipaddress
import json
import re

ENGINES = {
    "LM Studio": ("http://127.0.0.1:1234", "/v1/models", "/v1/chat/completions"),
    "Ollama": ("http://127.0.0.1:11434", "/api/tags", "/api/chat"),
}
MODES = ("Conversation", "Role-play", "Correct my writing")
LEVELS = ("A1 · Beginner", "A2 · Elementary", "B1 · Intermediate", "B2 · Upper intermediate", "C1 · Advanced", "C2 · Proficient")
LAN = tuple(map(ipaddress.ip_network, ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"]))
MAX_RESPONSE = 2_000_000

class TutorError(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def origin(raw):
    try:
        u = urlsplit(raw.strip())
        if u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.password is not None:
            raise ValueError
        if u.query or u.fragment or not u.port or u.port < 1 or u.path.rstrip("/") not in ("", "/v1", "/api"):
            raise ValueError
        if u.hostname == "localhost" and u.scheme == "http":
            host = "127.0.0.1"
        elif u.hostname == "localhost":
            host = "localhost"
        else:
            addr = ipaddress.ip_address(u.hostname)
            if "%" in u.hostname or not (addr.is_loopback or any(addr in net for net in LAN)):
                raise ValueError
            host = f"[{addr}]" if addr.version == 6 else str(addr)
        return f"{u.scheme}://{host}:{u.port}"
    except (ValueError, AttributeError):
        raise TutorError("Enter a local or private LAN address with its port, e.g. http://127.0.0.1:1234.") from None

def request(base, path, token="", payload=None):
    address = origin(base)
    token = token.strip()
    if token and not re.fullmatch(r"[!-~]{1,2048}", token):
        raise TutorError("The server token must contain only printable characters without spaces.")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(address + path, headers=headers, data=body)
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=12 if body is None else 180) as res:
            data = res.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise TutorError("The server reply was too large.")
            return json.loads(data)
    except HTTPError as e:
        if e.code in (401, 403):
            raise TutorError("Access denied. Check the server token and permissions.") from None
        if 300 <= e.code < 400:
            raise TutorError("The server returned a redirect. Enter the final local address directly.") from None
        if e.code == 404:
            raise TutorError("The server or model wasn’t found. Check the provider and refresh the model list.") from None
        raise TutorError(f"The model server returned HTTP {e.code}. Check that the model is available and supports chat.") from None
    except (URLError, TimeoutError, OSError):
        raise TutorError("Couldn’t reach the model server, or it timed out. Check the address and make sure the server is running.") from None
    except (ValueError, UnicodeError):
        raise TutorError("The server did not return valid JSON. Check the selected provider and address.") from None

def is_cloud_tag(name):
    return bool(re.search(r"(?i)(?:[:/-]cloud)(?:$|[:/.-])", name))

def models(engine, base, token=""):
    reply = request(base, ENGINES[engine][1], token)
    field = "data" if engine == "LM Studio" else "models"
    items = reply.get(field) if isinstance(reply, dict) else None
    if not isinstance(items, list):
        raise TutorError("That address didn’t return the selected provider’s model list.")
    names = []
    for item in items[:250]:
        if isinstance(item, dict):
            name = item.get("id") if engine == "LM Studio" else (item.get("model") or item.get("name"))
            if isinstance(name, str) and name and len(name) <= 240 and not is_cloud_tag(name):
                names.append(name)
    return sorted(set(names), key=str.casefold)

def instruction(language, level, mode, scenario):
    intro = (f"You are Lingua Lab, a patient language tutor. Target language: {language}. CEFR level: {level}. "
             "Use concise plain text, without Markdown headings. Adapt vocabulary and grammar to the level. "
             "Use the appropriate script and dialect, and explain corrections in English. "
             "Do not invent mistakes or claim only one wording is correct when other variants are valid. ")
    if mode == "Correct my writing":
        return intro + "Give a natural corrected version, up to three concrete explanations, and one short practice example."
    if mode == "Role-play":
        return intro + f"Stay in character in this practice scenario: {scenario}. Reply in the target language and ask only one question. If useful, put one brief coaching note underneath."
    return intro + "Reply in the target language, and ask one short follow-up question. For beginners add a short English gloss when helpful. Give at most one gentle correction per turn."

def chat(engine, base, token, model, system, history):
    model = model.strip()
    if not model or len(model) > 240:
        raise TutorError("Pick a model or enter its exact name in Connection.")
    if is_cloud_tag(model):
        raise TutorError("This looks like a cloud model. Choose a model installed on your machine or trusted LAN server.")
    messages = [{"role": "system", "content": system}] + [
        {"role": role, "content": value[:5000]} for role, value in history[-12:]
        if role in ("user", "assistant")
    ]
    payload = {"model": model, "messages": messages, "stream": False}
    if engine == "Ollama":
        payload["options"] = {"num_predict": 768, "temperature": 0.5}
    else:
        payload.update(max_tokens=768, temperature=0.5)
    reply = request(base, ENGINES[engine][2], token, payload)
    try:
        msg = reply["choices"][0]["message"] if engine == "LM Studio" else reply["message"]
        content = msg["content"]
        if isinstance(content, str):
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).split("<think>", 1)[0].strip()
            if content:
                return content
    except (KeyError, TypeError, IndexError):
        pass
    raise TutorError("The model returned no tutor reply. Try a chat/instruct model or one that answers without extended reasoning.")
