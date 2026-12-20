from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from crm_hygiene.checks import Issue, Severity, run_all_checks
from crm_hygiene.i18n import plural_uk
from crm_hygiene.models import Contact, Deal
from crm_hygiene.report import (
    MAX_LENGTH,
    build_report,
    mask_email,
    truncation_note,
)

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)


def contact(
    id_,
    first,
    last,
    email="x@kestrelanalytics.com",
    company="Kestrel Analytics",
    stage="lead",
    owner="1",
):
    return Contact(id_, first, last, email, company, stage, owner)


def deal(id_, name, stage, days_ago):
    return Deal(
        id_, name, Decimal(1000), stage, "Sales Pipeline", NOW - timedelta(days=days_ago), "1"
    )


@pytest.fixture
def messy_result():
    contacts = [
        contact("1", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com"),
        contact("2", "Emma", "Halvorsen", "  Emma.Halvorsen@KESTRELANALYTICS.COM "),
        contact("3", "Taras", "Moroz", "taras@nordwave.com", owner=None),
        contact("4", "Iryna", "Bondar", "iryna@oakline.com", company=None),
        *[contact(str(10 + i), "Anna", f"Lysenko{i}", email=None) for i in range(5)],
    ]
    deals = [
        deal("d1", "Kestrel Analytics – Pilot project", "Qualified To Buy", 60),
        deal("d2", "Oakline Retail – Renewal", "Closed Won", 90),
    ]
    return run_all_checks(contacts, deals, stale_days=30, now=NOW)


def test_report_structure(messy_result):
    text = build_report(messy_result, 30, today=TODAY, lang="uk")
    lines = text.splitlines()

    assert lines[0] == "🧹 <b>Аудит CRM · 14.12.2026</b>"
    assert lines[1] == "Перевірено 9 контактів і 2 угоди"
    assert "Знайдено проблем: <b>9</b> (🔴 7 · 🟠 1 · 🟡 1)" in text
    assert "🔴 <b>Можливі дублікати контактів: 1</b>" in text
    assert (
        "• Emma Halvorsen (id 1): збіг з id 2 (той самий email і те саме ім'я й компанія)"
    ) in text
    assert "🔴 <b>Угоди без руху понад 30 днів: 1</b>" in text
    assert "• Kestrel Analytics – Pilot project (id d1): «Qualified To Buy», 60 днів" in text
    assert "🟠 <b>Контакти без власника: 1</b>" in text
    assert "🟡 <b>Контакти без компанії: 1</b>" in text
    assert "💡 <b>Що робити:</b>" in text


def test_clean_checks_are_one_line_after_all_problems(messy_result):
    text = build_report(messy_result, 30, today=TODAY, lang="uk")
    clean_line = "✅ Без проблем: контакти без стадії життєвого циклу."

    assert text.count("✅") == 1
    assert clean_line in text.splitlines()
    last_problem = max(text.rindex(e + " <b>") for e in ("🔴", "🟠", "🟡"))
    assert last_problem < text.index(clean_line) < text.index("💡")


def test_clean_line_lists_every_zero_check_in_severity_order():
    result = run_all_checks(
        [contact("1", "Taras", "Moroz", owner=None)], [], stale_days=30, now=NOW
    )
    text = build_report(result, 30, today=TODAY, lang="uk")
    assert (
        "✅ Без проблем: контакти без email, можливі дублікати контактів, "
        "угоди без руху понад 30 днів, контакти без стадії життєвого циклу, "
        "контакти без компанії."
    ) in text
    assert "🟠 <b>Контакти без власника: 1</b>" in text


def test_report_shows_at_most_three_examples(messy_result):
    text = build_report(messy_result, 30, today=TODAY, lang="uk")
    block = text.split("Контакти без email: 5</b>\n")[1].split("\n\n")[0].splitlines()
    assert block == [
        "• Anna Lysenko0 (id 10)",
        "• Anna Lysenko1 (id 11)",
        "• Anna Lysenko2 (id 12)",
        "…і ще 2",
    ]


def test_report_never_contains_emails(messy_result):
    assert "@" not in build_report(messy_result, 30, today=TODAY, lang="uk")


def test_report_severity_order_high_first(messy_result):
    text = build_report(messy_result, 30, today=TODAY, lang="uk")
    assert text.index("🔴") < text.index("🟠 <b>") < text.index("🟡 <b>")


def test_clean_crm_gives_short_green_report():
    result = run_all_checks([contact("1", "Emma", "Halvorsen")], [], stale_days=30, now=NOW)
    text = build_report(result, 30, today=TODAY, lang="uk")
    assert "✅ <b>Проблем не знайдено.</b>" in text
    assert "Перевірено 1 контакт і 0 угод" in text
    assert "Що робити" not in text
    assert len(text.splitlines()) == 4


def test_names_are_html_escaped():
    result = run_all_checks(
        [contact("1", "<b>Evil</b>", "&Co", owner=None)], [], stale_days=30, now=NOW
    )
    text = build_report(result, 30, today=TODAY, lang="uk")
    assert "&lt;b&gt;Evil&lt;/b&gt; &amp;Co" in text
    assert "<b>Evil" not in text


def test_long_report_is_truncated_with_note():
    result = run_all_checks(
        [
            contact(str(i), "N" * 900, str(i), owner=None, company=None, stage=None, email=None)
            for i in range(5)
        ],
        [],
        stale_days=30,
        now=NOW,
    )
    text = build_report(result, 30, today=TODAY, lang="uk")

    assert len(text) <= MAX_LENGTH
    assert text.endswith(truncation_note("uk"))
    assert text.startswith("🧹 <b>Аудит CRM")
    assert text.count("<b>") == text.count("</b>")  # no tag cut in half


def test_stale_days_title_uses_plural():
    issue = Issue(
        "stale_deals",
        Severity.HIGH,
        "d1",
        "m",
        record_name="X",
        details={"stage": "Contract Sent", "days": 22},
    )
    result = run_all_checks([], [], stale_days=21)
    result = type(result)(
        issues=[issue],
        counts={**result.counts, "stale_deals": 1},
        contacts_checked=0,
        deals_checked=1,
        stale_days=21,
        by_severity={"high": 1, "medium": 0, "low": 0},
    )
    text = build_report(result, 21, today=TODAY, lang="uk")
    assert "Угоди без руху понад 21 день: 1" in text
    assert "«Contract Sent», 22 дні" in text


@pytest.mark.parametrize(
    ("n", "word"),
    [
        (0, "контактів"),
        (1, "контакт"),
        (2, "контакти"),
        (4, "контакти"),
        (5, "контактів"),
        (11, "контактів"),
        (12, "контактів"),
        (14, "контактів"),
        (21, "контакт"),
        (22, "контакти"),
        (25, "контактів"),
        (101, "контакт"),
        (111, "контактів"),
    ],
)
def test_plural_uk(n, word):
    assert plural_uk(n, "контакт", "контакти", "контактів") == word


def test_mask_email():
    assert mask_email("anna@x.com") == "a***@x.com"
    assert mask_email(None) == "—"
