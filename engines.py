"""Compatibility shim.

Provider code lives in the :mod:`engine` package. This module keeps the v0.1
``import engines`` path working. Do not add new code here.
"""
from __future__ import annotations

from engine.net import LAN, MAX_RESPONSE, TutorError, origin, request
from engine.prompts import LEVELS, MODES, SCENARIOS, instruction
from engine.providers import (
    DEFAULT_ENGINE,
    ENGINES,
    PROVIDERS,
    ConnectionCheck,
    Provider,
    ProviderConfig,
    chat,
    chat_structured,
    config_for,
    get_provider,
    is_cloud_tag,
    models,
    test_connection,
)

__all__ = [
    "DEFAULT_ENGINE",
    "ENGINES",
    "ConnectionCheck",
    "LAN",
    "LEVELS",
    "MAX_RESPONSE",
    "MODES",
    "PROVIDERS",
    "Provider",
    "ProviderConfig",
    "SCENARIOS",
    "TutorError",
    "chat",
    "chat_structured",
    "config_for",
    "get_provider",
    "instruction",
    "is_cloud_tag",
    "models",
    "origin",
    "request",
    "test_connection",
]
