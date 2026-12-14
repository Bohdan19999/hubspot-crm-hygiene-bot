"""Settings loaded from the environment (and a local .env file)."""

from __future__ import annotations

import os

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """A required setting is missing or invalid."""


def load_hubspot_token() -> str:
    """Return HUBSPOT_TOKEN from the environment or .env, or raise ConfigError."""
    load_dotenv()
    token = os.getenv("HUBSPOT_TOKEN", "").strip()
    if not token:
        raise ConfigError("HUBSPOT_TOKEN is not set: add it to .env (see .env.example).")
    return token
