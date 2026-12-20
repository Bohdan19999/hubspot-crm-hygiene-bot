"""Report language: English default, Ukrainian unchanged, CSV in the same language."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from crm_hygiene import cli
from crm_hygiene.checks import run_all_checks
from crm_hygiene.csv_export import build_rows
from crm_hygiene.i18n import DEFAULT_LANG
from crm_hygiene.models import Contact, Deal
from crm_hygiene.report import build_report
from crm_hygiene.telegram_notifier import API_URL

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
CYRILLIC = re.compile(r"[\u0400-\u04FF]")
TOKEN = "123456:TEST-secret-bot-token"
CHAT = "-1001234567890"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "weekly-audit.yml"


def contact(id_, first, last, email, company="Kestrel Analytics", stage="lead", owner="1"):
    return Contact(id_, first, last, email, company, stage, owner)


def deal(id_, name, stage, days_ago):
    return Deal(
        id_, name, Decimal(1000), stage, "Sales Pipeline", NOW - timedelta(days=days_ago), "1"
    )


CONTACTS = [
    contact("1", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com"),
    contact("2", "Emma", "Halvorsen", "  Emma.Halvorsen@KESTRELANALYTICS.COM "),
    contact("3", "Taras", "Moroz", "taras.moroz@nordwave.com", owner=None),
    contact("4", "Iryna", "Bondar", "iryna.bondar@oakline.com", company=None),
    contact("5", "Anna", "Lysenko", None),
    *[contact(str(10 + i), "Petro", f"Kravets{i}", f"p{i}@x.com", owner=None) for i in range(4)],
]
DEALS = [
    deal("d1", "Kestrel Analytics – Pilot project", "Qualified To Buy", 45),
    deal("d2", "Oakline Retail – Renewal", "Contract Sent", 10),
]


@pytest.fixture
def result():
    return run_all_checks(CONTACTS, DEALS, stale_days=30, now=NOW)


# The exact Ukrainian report, so an accidental change in wording or layout is noticed.
UK_GOLDEN = "\n".join(  # noqa: FLY002 - one line per report line
    [
        "🧹 <b>Аудит CRM · 14.12.2026</b>",
        "Перевірено 9 контактів і 2 угоди",
        "Знайдено проблем: <b>9</b> (🔴 3 · 🟠 5 · 🟡 1)",
        "",
        "🔴 <b>Можливі дублікати контактів: 1</b>",
        "• Emma Halvorsen (id 1): збіг з id 2 (той самий email і те саме ім'я й компанія)",
        "",
        "🔴 <b>Контакти без email: 1</b>",
        "• Anna Lysenko (id 5)",
        "",
        "🔴 <b>Угоди без руху понад 30 днів: 1</b>",
        "• Kestrel Analytics – Pilot project (id d1): «Qualified To Buy», 45 днів",
        "",
        "🟠 <b>Контакти без власника: 5</b>",
        "• Taras Moroz (id 3)",
        "• Petro Kravets0 (id 10)",
        "• Petro Kravets1 (id 11)",
        "…і ще 2",
        "",
        "🟡 <b>Контакти без компанії: 1</b>",
        "• Iryna Bondar (id 4)",
        "",
        "✅ Без проблем: записи з деактивованим власником, контакти без стадії життєвого циклу.",
        "",
        "💡 <b>Що робити:</b>",
        "1. Перегляньте можливі дублікати й об'єднайте ті, що справді є однією людиною.",
        "2. Знайдіть email для контактів без нього, інакше з ними неможливо зв'язатися.",
        "3. Пройдіться з власниками по угодах без руху: оновіть стадію, заплануйте наступний крок або закрийте угоду.",
        "4. Призначте власника контактам без нього, щоб ними хтось займався.",
        "5. Додайте компанію контактам без неї.",
        "",
        "<i>Бот лише читає CRM і нічого в ній не змінює.</i>",
    ]
)
UK_GOLDEN_CLEAN = "\n".join(  # noqa: FLY002
    [
        "🧹 <b>Аудит CRM · 14.12.2026</b>",
        "Перевірено 1 контакт і 0 угод",
        "",
        "✅ <b>Проблем не знайдено.</b> CRM в порядку, так тримати!",
    ]
)


# ---- Ukrainian golden report -------------------------------------------------------


def test_ukrainian_report_matches_golden(result):
    assert build_report(result, 30, today=TODAY, lang="uk") == UK_GOLDEN


def test_ukrainian_clean_report_matches_golden():
    clean = run_all_checks(
        [contact("1", "Emma", "Halvorsen", "e@x.com")], [], stale_days=30, now=NOW
    )
    assert build_report(clean, 30, today=TODAY, lang="uk") == UK_GOLDEN_CLEAN


# ---- English is the default and has no Cyrillic ----------------------------------


def test_default_language_is_english(result):
    assert DEFAULT_LANG == "en"
    assert build_report(result, 30, today=TODAY).startswith("🧹 <b>CRM audit · 14.12.2026</b>")


def test_english_report_has_no_cyrillic_and_new_footer(result):
    text = build_report(result, 30, today=TODAY, lang="en")
    assert CYRILLIC.search(text) is None
    assert text.splitlines()[-1] == (
        "<i>The bot only reads the CRM and never changes anything in it.</i>"
    )
    for line in (
        "Checked 9 contacts and 2 deals",
        "🔴 <b>Contacts without email: 1</b>",
        "🟠 <b>Contacts without owner: 5</b>",
        "…and 2 more",
        "✅ No issues: records with a deactivated owner, contacts without lifecycle stage.",
        "💡 <b>What to do:</b>",
    ):
        assert line in text


# ---- CSV details follow the report language --------------------------------------


def test_csv_details_in_english_have_no_cyrillic(result):
    rows = build_rows(result, None, CONTACTS, lang="en")
    details = {r["check"]: r["details"] for r in rows}
    assert details["contacts_missing_email"] == "no email"
    assert details["stale_deals"] == "stage 'Qualified To Buy' for 45 days (limit 30)"
    assert details["possible_duplicates"] == (
        "possible duplicate (same email and same name and company); group of 2 contacts"
    )
    assert all(CYRILLIC.search(r["details"]) is None for r in rows)


def test_csv_details_in_ukrainian(result):
    rows = build_rows(result, None, CONTACTS, lang="uk")
    details = {r["check"]: r["details"] for r in rows}
    assert details == {
        "contacts_without_owner": "немає власника",
        "contacts_missing_company": "немає компанії",
        "contacts_missing_email": "немає email",
        "possible_duplicates": "можливий дублікат (той самий email і те саме ім'я й "
        "компанія); контактів у групі: 2",
        "stale_deals": "стадія «Qualified To Buy»: 45 днів (ліміт 30)",
    }


def test_csv_columns_and_check_ids_stay_english(result):
    for lang in ("uk", "en"):
        rows = build_rows(result, None, CONTACTS, lang=lang)
        assert {r["severity"] for r in rows} <= {"high", "medium", "low"}
        assert {r["record_type"] for r in rows} == {"contact", "deal"}


# ---- CLI: one language for report, caption and CSV ---------------------------------


class FakeHubSpot:
    def __init__(self, _token): ...
    def __enter__(self):
        return self

    def __exit__(self, *a): ...
    def get_contacts(self):
        return CONTACTS

    def get_deals(self):
        return DEALS

    def get_contact_histories(self, contacts):
        return {}

    def get_companies(self):
        return []

    def get_deactivated_owners(self):
        return []

    def get_deal_activities(self, deal_ids):
        return {}


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", FakeHubSpot)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    with respx.mock:
        message = respx.post(f"{API_URL}/bot{TOKEN}/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        document = respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        yield message, document


@pytest.mark.parametrize(
    ("args", "env", "title", "caption", "detail"),
    [
        ([], None, "CRM audit", "Full list of issues as CSV: 10 rows.", "no owner"),
        ([], "uk", "Аудит CRM", "Повний список проблем у CSV: 10 рядків.", "немає власника"),
        (["--lang", "en"], "uk", "CRM audit", "Full list of issues as CSV: 10 rows.", "no owner"),
        (
            ["--lang", "uk"],
            "en",
            "Аудит CRM",
            "Повний список проблем у CSV: 10 рядків.",
            "немає власника",
        ),
    ],
)
def test_report_caption_and_csv_share_one_language(
    telegram, monkeypatch, args, env, title, caption, detail
):
    if env:
        monkeypatch.setenv("REPORT_LANG", env)
    message, document = telegram

    assert cli.main(["run", *args]) == 0

    assert title in json.loads(message.calls[0].request.content)["text"]
    body = document.calls[0].request.content.decode("utf-8")
    assert caption in body
    assert detail in body


# ---- invalid language ---------------------------------------------------------------


def test_invalid_report_lang_gives_clear_error_before_any_request(monkeypatch, capsys):
    fetched = []
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: fetched.append(1) or "x")
    monkeypatch.setenv("REPORT_LANG", "de")

    with respx.mock(assert_all_called=False) as mock:
        assert cli.main(["run", "--dry-run"]) == 1
        assert len(mock.calls) == 0

    err = capsys.readouterr().err
    assert "REPORT_LANG='de' is not supported: use en or uk." in err
    assert fetched == []


def test_invalid_lang_flag_is_rejected_by_argparse(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "--lang", "de", "--dry-run"])
    assert exc.value.code == 2
    assert "invalid choice: 'de'" in capsys.readouterr().err


# ---- workflow --------------------------------------------------------------------------


def test_weekly_workflow_sends_english_report():
    text = WORKFLOW.read_text(encoding="utf-8")
    run_step = text.split("- name: Run audit and send report to Telegram", 1)[1]
    assert "REPORT_LANG: en" in run_step
