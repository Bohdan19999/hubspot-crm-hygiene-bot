"""Send messages and files through the Telegram Bot API (sendMessage, sendDocument).

The bot token is part of the API URL, so it must never reach logs or errors:
- httpx logs every request URL at INFO level, so its logger is capped at WARNING;
- errors are built from Telegram's `description` only, with the token scrubbed;
- network exceptions are re-raised with their type name only, never chained.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from crm_hygiene.config import load_telegram_settings

API_URL = "https://api.telegram.org"
TELEGRAM_LIMIT = 4096
CAPTION_LIMIT = 1024
DOCUMENT_LIMIT_BYTES = 50 * 1024 * 1024  # Bot API upload limit

logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


class TelegramError(RuntimeError):
    """Sending to Telegram failed."""


class TelegramNotifier:
    def __init__(
        self,
        token: str,
        chat_id: str,
        *,
        timeout: float = 15.0,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        api_url: str = API_URL,
    ) -> None:
        if not token or not chat_id:
            raise ValueError("Telegram token and chat id are required")
        self._token = token
        self._chat_id = chat_id
        self._base_url = f"{api_url}/bot{token}"
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"TelegramNotifier(chat_id={self._chat_id!r})"

    def send_message(self, text: str) -> None:
        if not text.strip():
            raise ValueError("Message is empty")
        if len(text) > TELEGRAM_LIMIT:
            raise ValueError(f"Message is {len(text)} characters; Telegram allows {TELEGRAM_LIMIT}")
        self._post(
            "sendMessage",
            json={
                "chat_id": self._chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )

    def send_document(
        self, path: str | Path, caption: str = "", filename: str | None = None
    ) -> None:
        """Upload a file (multipart/form-data) with an optional plain-text caption."""
        path = Path(path)
        if not path.is_file():
            raise ValueError(f"File not found: {path}")
        if len(caption) > CAPTION_LIMIT:
            raise ValueError(
                f"Caption is {len(caption)} characters; Telegram allows {CAPTION_LIMIT}"
            )
        content = path.read_bytes()  # read once, so every retry re-sends the same bytes
        if len(content) > DOCUMENT_LIMIT_BYTES:
            raise ValueError(
                f"File is {len(content)} bytes; Telegram bots can upload "
                f"at most {DOCUMENT_LIMIT_BYTES}"
            )
        data = {"chat_id": self._chat_id}
        if caption:
            data["caption"] = caption
        name = filename or path.name
        mime = "text/csv" if name.lower().endswith(".csv") else "application/octet-stream"
        self._post("sendDocument", data=data, files={"document": (name, content, mime)})

    # ---- internals ----------------------------------------------------------------

    def _post(self, method: str, **request: Any) -> None:
        url = f"{self._base_url}/{method}"
        for attempt in range(self._max_retries + 1):
            try:
                resp = httpx.post(url, timeout=self._timeout, **request)
            except httpx.TimeoutException:
                raise TelegramError(
                    f"Telegram did not answer within {self._timeout:g}s (timeout)"
                ) from None
            except httpx.HTTPError as exc:
                raise TelegramError(
                    f"Network error calling Telegram: {type(exc).__name__}"
                ) from None

            data = _json(resp)
            if resp.status_code == 200 and data.get("ok"):
                return
            if resp.status_code == 429 and attempt < self._max_retries:
                delay = float((data.get("parameters") or {}).get("retry_after", 1))
                log.warning("Telegram rate limit on %s, retrying in %.0fs", method, delay)
                self._sleep(delay)
                continue
            raise TelegramError(self._explain(resp.status_code, data))
        raise TelegramError("Telegram is still rate-limiting after retries")

    def _explain(self, status: int, data: dict[str, Any]) -> str:
        desc = self._scrub(str(data.get("description") or "no description"))
        hints = {
            401: "TELEGRAM_BOT_TOKEN is wrong or revoked: check it in .env.",
            404: "TELEGRAM_BOT_TOKEN looks malformed: check it in .env.",
            403: "The bot can't write to this chat: start a chat with the bot or add it "
            "to the group/channel.",
            413: "The file is too large for Telegram.",
        }
        hint = hints.get(status, "")
        if status == 400 and "chat not found" in desc.lower():
            hint = "TELEGRAM_CHAT_ID is wrong, or the chat hasn't messaged the bot yet."
        elif status == 400 and "parse" in desc.lower():
            hint = "The report contains invalid HTML."
        return f"Telegram refused the request ({status}: {desc}). {hint}".strip()

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "***")


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def send_message(text: str) -> None:
    """Send `text` to TELEGRAM_CHAT_ID using TELEGRAM_BOT_TOKEN from .env."""
    token, chat_id = load_telegram_settings()
    TelegramNotifier(token, chat_id).send_message(text)


def send_document(path: str | Path, caption: str = "") -> None:
    """Send a file to TELEGRAM_CHAT_ID using TELEGRAM_BOT_TOKEN from .env."""
    token, chat_id = load_telegram_settings()
    TelegramNotifier(token, chat_id).send_document(path, caption)
