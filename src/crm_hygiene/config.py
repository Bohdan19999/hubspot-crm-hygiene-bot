"""Settings loaded from the environment (and a local .env file)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from crm_hygiene.i18n import DEFAULT_LANG, SUPPORTED_LANGS


class ConfigError(RuntimeError):
    """A required setting is missing or invalid."""


def load_hubspot_token() -> str:
    """Return HUBSPOT_TOKEN from the environment or .env, or raise ConfigError."""
    load_dotenv()
    token = os.getenv("HUBSPOT_TOKEN", "").strip()
    if not token:
        raise ConfigError("HUBSPOT_TOKEN is not set: add it to .env (see .env.example).")
    return token


def load_portal_id() -> str | None:
    """Return the optional HUBSPOT_PORTAL_ID (digits only), or None when it isn't set."""
    load_dotenv()
    portal_id = os.getenv("HUBSPOT_PORTAL_ID", "").strip()
    if not portal_id:
        return None
    if not portal_id.isdigit():
        raise ConfigError("HUBSPOT_PORTAL_ID must be the numeric Hub ID of your portal.")
    return portal_id


def load_report_lang() -> str:
    """Return REPORT_LANG (en | uk) from the environment or .env; default en."""
    load_dotenv()
    lang = os.getenv("REPORT_LANG", "").strip().lower() or DEFAULT_LANG
    if lang not in SUPPORTED_LANGS:
        raise ConfigError(f"REPORT_LANG={lang!r} is not supported: use "
                          f"{' or '.join(SUPPORTED_LANGS)}.")
    return lang


def load_telegram_settings() -> tuple[str, str]:
    """Return (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID) or raise ConfigError."""
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    missing = [n for n, v in (("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", chat_id))
               if not v]
    if missing:
        raise ConfigError(f"{' and '.join(missing)} not set: add to .env (see .env.example).")
    return token, chat_id
