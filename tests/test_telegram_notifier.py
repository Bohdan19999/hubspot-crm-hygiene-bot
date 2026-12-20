import json

import httpx
import pytest
import respx

from crm_hygiene import cli
from crm_hygiene.config import ConfigError, load_telegram_settings
from crm_hygiene.telegram_notifier import API_URL, TelegramError, TelegramNotifier

TOKEN = "123456:TEST-secret-bot-token"
CHAT = "-1001234567890"
URL = f"{API_URL}/bot{TOKEN}/sendMessage"


@pytest.fixture
def notifier():
    return TelegramNotifier(TOKEN, CHAT, sleep=lambda _s: None)


@respx.mock
def test_send_message_posts_html_to_chat(notifier):
    route = respx.post(URL).mock(return_value=httpx.Response(200, json={"ok": True}))

    notifier.send_message("🧹 <b>Аудит CRM</b>")

    assert route.call_count == 1
    body = json.loads(route.calls[0].request.content)
    assert body["chat_id"] == CHAT
    assert body["text"] == "🧹 <b>Аудит CRM</b>"
    assert body["parse_mode"] == "HTML"


@respx.mock
def test_401_gives_clear_error_without_token(notifier):
    respx.post(URL).mock(
        return_value=httpx.Response(
            401, json={"ok": False, "error_code": 401, "description": f"Unauthorized {TOKEN}"}
        )
    )

    with pytest.raises(TelegramError) as exc_info:
        notifier.send_message("hi")

    message = str(exc_info.value)
    assert "TELEGRAM_BOT_TOKEN" in message
    assert TOKEN not in message
    assert TOKEN not in repr(notifier)
    assert exc_info.value.__cause__ is None


@respx.mock
def test_chat_not_found_hint(notifier):
    respx.post(URL).mock(
        return_value=httpx.Response(
            400, json={"ok": False, "description": "Bad Request: chat not found"}
        )
    )
    with pytest.raises(TelegramError, match="TELEGRAM_CHAT_ID"):
        notifier.send_message("hi")


@respx.mock
def test_timeout_error_without_token(notifier):
    respx.post(URL).mock(side_effect=httpx.ConnectTimeout(f"timed out {URL}"))
    with pytest.raises(TelegramError, match="timeout") as exc_info:
        notifier.send_message("hi")
    assert TOKEN not in str(exc_info.value)


@respx.mock
def test_429_is_retried():
    pauses = []
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 3}}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    TelegramNotifier(TOKEN, CHAT, sleep=pauses.append).send_message("hi")
    assert pauses == [3.0]
    assert route.call_count == 2


def test_too_long_message_is_rejected_before_sending(notifier):
    with pytest.raises(ValueError, match="4096"):
        notifier.send_message("x" * 4097)


def test_missing_settings_raise_config_error(monkeypatch):
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
        load_telegram_settings()


@respx.mock
def test_cli_dry_run_prints_and_sends_nothing(monkeypatch, capsys):
    class FakeHubSpot:
        def __init__(self, _token): ...
        def __enter__(self):
            return self

        def __exit__(self, *a): ...
        def get_contacts(self):
            return []

        def get_deals(self):
            return []

        def get_contact_histories(self, contacts):
            return {}

        def get_companies(self):
            return []

        def get_deactivated_owners(self):
            return []

        def get_deal_activities(self, deal_ids):
            return {}

    telegram = respx.post(url__startswith=API_URL)
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", FakeHubSpot)

    assert cli.main(["run", "--stale-days", "30", "--dry-run"]) == 0
    assert "CRM audit" in capsys.readouterr().out
    assert telegram.call_count == 0
