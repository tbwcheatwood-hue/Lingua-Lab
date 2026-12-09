"""Bounded HTTP for explicitly configured model servers."""
from __future__ import annotations

import ipaddress
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_RESPONSE = 2_000_000
LAN = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
)


class TutorError(Exception):
    """A user-facing provider failure."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(raw: str) -> str:
    """Validate and normalise a loopback or private-LAN base URL.

    Rejects public hosts, credentials in the URL, query strings, fragments and
    any path other than the provider root, ``/v1`` or ``/api``.
    """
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
        raise TutorError(
            "Enter a local or private LAN address with its port, e.g. http://127.0.0.1:1234."
        ) from None


def request(base: str, path: str, token: str = "", payload=None, timeout: float | None = None):
    """Send one JSON request to a validated provider origin."""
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
    if timeout is None:
        timeout = 12 if body is None else 180
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as res:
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
