"""Local model and speech adapters.

Nothing in this package imports Tk. Network calls are bounded, and optional
speech dependencies are only imported when the user asks for speech.
"""
from __future__ import annotations

from engine.net import TutorError, origin, request
from engine.prompts import LEVELS, MODES, SCENARIOS, instruction
from engine.providers import (
    DEFAULT_ENGINE,
    ENGINES,
    PROVIDERS,
    Provider,
    ProviderConfig,
    chat,
    config_for,
    get_provider,
    is_cloud_tag,
    models,
)

__all__ = [
    "DEFAULT_ENGINE",
    "ENGINES",
    "LEVELS",
    "MODES",
    "PROVIDERS",
    "Provider",
    "ProviderConfig",
    "SCENARIOS",
    "TutorError",
    "chat",
    "config_for",
    "get_provider",
    "instruction",
    "is_cloud_tag",
    "models",
    "origin",
    "request",
]
