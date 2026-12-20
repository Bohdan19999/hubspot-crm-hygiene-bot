import pytest

SETTINGS = (
    "HUBSPOT_TOKEN",
    "HUBSPOT_PORTAL_ID",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "REPORT_LANG",
    "STALE_DEAL_DAYS",
    "OWNER_ROUTES",
    "OWNER_ROUTES_FILE",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Tests never read the real .env and never write files into the repository."""
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
