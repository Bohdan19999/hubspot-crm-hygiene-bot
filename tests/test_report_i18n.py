import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from crm_hygiene import cli
from crm_hygiene.checks import run_all_checks
from crm_hygiene.config import ConfigError, load_report_lang
from crm_hygiene.i18n import PLURAL_RULES, SUPPORTED_LANGS, TEXTS, Translator, plural_en
from crm_hygiene.models import Contact, Deal
from crm_hygiene.report import MAX_LENGTH, build_report, split_message

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def contact(id_, first, last, email, company="Kestrel Analytics", stage="lead", owner="1"):
    return Contact(id_, first, last, email, company, stage, owner)


def deal(id_, name, stage, days_ago):
    return Deal(
        id_, name, Decimal(1000), stage, "Sales Pipeline", NOW - timedelta(days=days_ago), "1"
    )


@pytest.fixture
def result():
    contacts = [
        contact("1", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com"),
        contact("2", "Emma", "Halvorsen", "  Emma.Halvorsen@KESTRELANALYTICS.COM "),
        contact("3", "Taras", "Moroz", "taras.moroz@nordwave.com", owner=None),
        contact("4", "Iryna", "Bondar", "iryna.bondar@oakline.com", company=None),
        contact("5", "Anna", "Lysenko", None),
    ]
    deals = [
        deal("d1", "Kestrel Analytics – Pilot project", "Qualified To Buy", 45),
        deal("d2", "Oakline Retail – Renewal", "Contract Sent", 10),
    ]
    return run_all_checks(contacts, deals, stale_days=30, now=NOW)


@pytest.fixture
def clean_result():
    return run_all_checks(
        [contact("1", "Emma", "Halvorsen", "emma@kestrelanalytics.com")],
        [deal("d1", "Fresh deal", "Contract Sent", 3)],
        stale_days=30,
        now=NOW,
    )


EXPECTED = {
    "uk": [
        "🧹 <b>Аудит CRM · 14.12.2026</b>",
        "Перевірено 5 контактів і 2 угоди",
        "Знайдено проблем: <b>5</b> (🔴 3 · 🟠 1 · 🟡 1)",
        "🔴 <b>Контакти без email: 1</b>",
        "🔴 <b>Можливі дублікати контактів: 1</b>",
        "• Emma Halvorsen (id 1): збіг з id 2 (той самий email і те саме ім'я й компанія)",
        "🔴 <b>Угоди без руху понад 30 днів: 1</b>",
        "• Kestrel Analytics – Pilot project (id d1): «Qualified To Buy», 45 днів",
        "🟠 <b>Контакти без власника: 1</b>",
        "🟡 <b>Контакти без компанії: 1</b>",
        "✅ Без проблем: записи з деактивованим власником, контакти без стадії життєвого циклу.",
        "💡 <b>Що робити:</b>",
        "<i>Бот лише читає CRM і нічого в ній не змінює.</i>",
    ],
    "en": [
        "🧹 <b>CRM audit · 14.12.2026</b>",
        "Checked 5 contacts and 2 deals",
        "Issues found: <b>5</b> (🔴 3 · 🟠 1 · 🟡 1)",
        "🔴 <b>Contacts without email: 1</b>",
        "🔴 <b>Possible duplicate contacts: 1</b>",
        "• Emma Halvorsen (id 1): matches id 2 (same email and same name and company)",
        "🔴 <b>Deals with no movement for over 30 days: 1</b>",
        "• Kestrel Analytics – Pilot project (id d1): “Qualified To Buy”, 45 days",
        "🟠 <b>Contacts without owner: 1</b>",
        "🟡 <b>Contacts without company: 1</b>",
        "✅ No issues: records with a deactivated owner, contacts without lifecycle stage.",
        "💡 <b>What to do:</b>",
        "<i>The bot only reads the CRM and never changes anything in it.</i>",
    ],
}


def _assert_well_formed(text):
    assert len(text) <= MAX_LENGTH
    for tag in ("b", "i"):
        assert text.count(f"<{tag}>") == text.count(f"</{tag}>")
    assert "{" not in text and "}" not in text  # no unfilled placeholders
    assert "None" not in text


# ---- every language -------------------------------------------------------------


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_report_contains_expected_lines(result, lang):
    lines = build_report(result, 30, today=TODAY, lang=lang).splitlines()
    for expected in EXPECTED[lang]:
        assert expected in lines, expected


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_report_has_no_email_addresses(result, lang):
    text = build_report(result, 30, today=TODAY, lang=lang)
    assert EMAIL_RE.search(text) is None
    assert "@" not in text


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_report_escapes_html(lang):
    evil = run_all_checks(
        [contact("<1>", "<b>Evil</b>", "&Co", "x@y.com", owner=None)],
        [deal("d<9>", "<script>x</script>", "Stage <A>", 60)],
        stale_days=30,
        now=NOW,
    )
    text = build_report(evil, 30, today=TODAY, lang=lang)
    assert "&lt;b&gt;Evil&lt;/b&gt; &amp;Co (id &lt;1&gt;)" in text
    assert "&lt;script&gt;x&lt;/script&gt; (id d&lt;9&gt;)" in text
    assert "Stage &lt;A&gt;" in text
    assert "<script>" not in text and "<b>Evil" not in text
    _assert_well_formed(text)


@pytest.mark.parametrize(
    ("lang", "green", "checked"),
    [
        (
            "uk",
            "✅ <b>Проблем не знайдено.</b> CRM в порядку, так тримати!",
            "Перевірено 1 контакт і 1 угоду",
        ),
        (
            "en",
            "✅ <b>No issues found.</b> The CRM is in good shape, keep it up!",
            "Checked 1 contact and 1 deal",
        ),
    ],
)
def test_zero_issues_gives_short_green_report(clean_result, lang, green, checked):
    text = build_report(clean_result, 30, today=TODAY, lang=lang)
    lines = text.splitlines()
    assert lines[1] == checked
    assert green in lines
    assert len(lines) == 4
    assert "💡" not in text and "🔴" not in text
    _assert_well_formed(text)


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_full_report_is_well_formed(result, lang):
    _assert_well_formed(build_report(result, 30, today=TODAY, lang=lang))


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_long_report_is_split_without_losing_lines(lang):
    many = run_all_checks(
        [
            contact(str(i), "&" * 900, str(i), None, company=None, stage=None, owner=None)
            for i in range(5)
        ],
        [],
        stale_days=30,
        now=NOW,
    )
    text = build_report(many, 30, today=TODAY, lang=lang)
    parts = split_message(text)

    assert len(text) > MAX_LENGTH and len(parts) > 1
    for part in parts:
        _assert_well_formed(part)
    lines = [line for part in parts for line in part.splitlines() if line]
    assert lines == [line for line in text.splitlines() if line]


# ---- English specifics ----------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "word"),
    [(0, "contacts"), (1, "contact"), (2, "contacts"), (11, "contacts"), (21, "contacts")],
)
def test_plural_en(n, word):
    assert plural_en(n, "contact", "contacts") == word


def test_english_singular_forms():
    one = run_all_checks(
        [contact("1", "Taras", "Moroz", "t@x.com", owner=None)],
        [deal("d1", "Old deal", "Contract Sent", 2)],
        stale_days=1,
        now=NOW,
    )
    text = build_report(one, 1, today=TODAY, lang="en")
    assert "Checked 1 contact and 1 deal" in text
    assert "🔴 <b>Deals with no movement for over 1 day: 1</b>" in text
    assert "“Contract Sent”, 2 days" in text


def test_no_ukrainian_left_in_english_report(result):
    text = build_report(result, 30, today=TODAY, lang="en")
    assert re.search(r"[а-яіїєґА-ЯІЇЄҐ]", text) is None


# ---- dictionaries and settings --------------------------------------------------


def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    return type(value).__name__


def test_all_languages_have_the_same_keys():
    shapes = {lang: _shape(TEXTS[lang]) for lang in SUPPORTED_LANGS}
    assert shapes["en"] == shapes["uk"]


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_noun_forms_match_plural_rule(lang):
    rule = PLURAL_RULES[lang]
    for key, value in TEXTS[lang].items():
        if isinstance(value, tuple):
            assert rule(1, *value) == value[0], key


def test_unknown_language_is_rejected():
    with pytest.raises(ValueError, match="de"):
        Translator("de")


@pytest.mark.parametrize(
    ("env", "expected"), [(None, "en"), ("", "en"), ("en", "en"), (" UK ", "uk"), ("uk", "uk")]
)
def test_load_report_lang(monkeypatch, env, expected):
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    if env is None:
        monkeypatch.delenv("REPORT_LANG", raising=False)
    else:
        monkeypatch.setenv("REPORT_LANG", env)
    assert load_report_lang() == expected


def test_load_report_lang_rejects_unknown(monkeypatch):
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    monkeypatch.setenv("REPORT_LANG", "de")
    with pytest.raises(ConfigError, match="REPORT_LANG"):
        load_report_lang()


class _FakeHubSpot:
    def __init__(self, _token): ...
    def __enter__(self):
        return self

    def __exit__(self, *a): ...
    def get_contacts(self):
        return [contact("1", "Taras", "Moroz", "t@x.com", owner=None)]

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


def test_cli_lang_flag_overrides_env(monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", _FakeHubSpot)
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    monkeypatch.setenv("REPORT_LANG", "uk")

    assert cli.main(["run", "--lang", "en", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "CRM audit" in out and "Contacts without owner: 1" in out


def test_cli_uses_report_lang_from_env(monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", _FakeHubSpot)
    monkeypatch.setattr("crm_hygiene.config.load_dotenv", lambda: None)
    monkeypatch.setenv("REPORT_LANG", "en")

    assert cli.main(["run", "--dry-run"]) == 0
    assert "Checked 1 contact and 0 deals" in capsys.readouterr().out


def test_cli_rejects_unknown_lang():
    with pytest.raises(SystemExit):
        cli.main(["run", "--lang", "de", "--dry-run"])
