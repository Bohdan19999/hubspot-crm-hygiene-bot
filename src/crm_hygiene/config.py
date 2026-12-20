"""Settings loaded from the environment (and a local .env file)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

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
        raise ConfigError(
            f"REPORT_LANG={lang!r} is not supported: use {' or '.join(SUPPORTED_LANGS)}."
        )
    return lang


def load_telegram_settings() -> tuple[str, str]:
    """Return (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID) or raise ConfigError."""
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    missing = [
        n for n, v in (("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", chat_id)) if not v
    ]
    if missing:
        raise ConfigError(f"{' and '.join(missing)} not set: add to .env (see .env.example).")
    return token, chat_id


_CHAT_ID = re.compile(r"^(-?\d+|@[A-Za-z][A-Za-z0-9_]{4,})$")


def parse_owner_routes(text: str) -> dict[str, str]:
    """Parse 'owner=chat, owner=chat' into {owner: chat}.

    `owner` is a HubSpot owner ID (digits) or the owner's email; `chat` is a Telegram chat
    ID (digits, '-' for groups) or a public @channel. Emails are lower-cased.
    """
    routes: dict[str, str] = {}
    for pair in re.split(r"[,;\n]", text):
        if not pair.strip():
            continue
        key, sep, chat = (x.strip() for x in pair.partition("="))
        routes.update(_route(key if sep else pair.strip(), chat))
    return routes


def _route(key: str, chat: str) -> dict[str, str]:
    if not key or not chat:
        raise ConfigError(f"Owner route {key!r} needs the form owner=telegram_chat_id.")
    if not (key.isdigit() or "@" in key):
        raise ConfigError(f"Owner route key {key!r} must be a HubSpot owner ID or an email.")
    if not _CHAT_ID.match(chat):
        raise ConfigError(f"Owner route for {key!r}: {chat!r} is not a Telegram chat ID.")
    return {key.lower(): chat}


def load_owner_routes() -> dict[str, str]:
    """Owner -> Telegram chat routes for personal reports; {} when none are configured.

    Read from OWNER_ROUTES (inline 'owner=chat' pairs) and/or OWNER_ROUTES_FILE (a JSON
    object {"owner": "chat"}). On a clash OWNER_ROUTES wins.
    """
    load_dotenv()
    routes: dict[str, str] = {}
    path = os.getenv("OWNER_ROUTES_FILE", "").strip()
    if path:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ConfigError(f"OWNER_ROUTES_FILE {path!r} not found.") from None
        except json.JSONDecodeError as exc:
            raise ConfigError(f"OWNER_ROUTES_FILE {path!r} is not valid JSON: {exc}") from None
        if not isinstance(data, dict):
            raise ConfigError('OWNER_ROUTES_FILE must hold a JSON object {"owner": "chat"}.')
        for key, chat in data.items():
            if key.startswith("_"):  # "_comment" keys
                continue
            routes.update(_route(str(key).strip(), str(chat).strip()))
    routes.update(parse_owner_routes(os.getenv("OWNER_ROUTES", "")))
    return routes
