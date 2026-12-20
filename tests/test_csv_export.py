import csv
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
import respx

from crm_hygiene import cli
from crm_hygiene.checks import run_all_checks
from crm_hygiene.config import ConfigError, load_portal_id
from crm_hygiene.csv_export import COLUMNS, build_rows, safe_cell, write_issues_csv
from crm_hygiene.models import Contact, Deal
from crm_hygiene.telegram_notifier import API_URL, TelegramError, TelegramNotifier

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
PORTAL = "147258369"
TOKEN = "123456:TEST-secret-bot-token"
CHAT = "-1001234567890"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def contact(id_, first, last, email, company="Kestrel Analytics", stage="lead", owner="1"):
    return Contact(id_, first, last, email, company, stage, owner)


def deal(id_, name, stage, days_ago):
    return Deal(
        id_, name, Decimal(1000), stage, "Sales Pipeline", NOW - timedelta(days=days_ago), "1"
    )


CONTACTS = [
    # duplicate group 1: email, 3 members (third matches by email only)
    contact("1", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com"),
    contact("2", "Emma", "Halvorsen", "  Emma.Halvorsen@KESTRELANALYTICS.COM "),
    contact("3", "Е.", "Гальворсен", "EMMA.HALVORSEN@kestrelanalytics.com", company=None),
    # duplicate group 2: name + company, different emails
    contact("4", "Тарас", "Мороз", "taras@nordwave.com", "Nordwave Systems"),
    contact("5", "Тарас", "Мороз", "t.moroz@nordwave.com", "Nordwave Systems"),
    contact("6", "Iryna", "Bondar", "iryna.bondar@oakline.com", owner=None),
    contact("7", "Anna", "Lysenko", None),
]
DEALS = [
    deal("d1", "Kestrel Analytics – Pilot", "Qualified To Buy", 45),
    deal("d2", "Fresh deal", "Contract Sent", 10),
    deal("d3", "Won deal", "Closed Won", 90),
]


@pytest.fixture
def result():
    return run_all_checks(CONTACTS, DEALS, stale_days=30, now=NOW)


def read_csv(path):
    raw = path.read_bytes()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return raw, list(csv.DictReader(f))


# ---- structure ------------------------------------------------------------------


def test_csv_has_bom_header_and_columns(result, tmp_path):
    path = tmp_path / "audit.csv"
    write_issues_csv(result, path, PORTAL, CONTACTS)
    raw, rows = read_csv(path)

    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
    header = raw[3:].split(b"\r\n", 1)[0].decode()
    assert header.split(",") == COLUMNS
    assert COLUMNS[:7] == [
        "check",
        "severity",
        "record_type",
        "record_id",
        "name",
        "details",
        "hubspot_url",
    ]
    assert all(set(r) == set(COLUMNS) for r in rows)


def test_cyrillic_names_survive_round_trip(result, tmp_path):
    path = tmp_path / "audit.csv"
    write_issues_csv(result, path, PORTAL, CONTACTS)
    names = {r["name"] for r in read_csv(path)[1]}
    assert {"Тарас Мороз", "Е. Гальворсен"} <= names


def test_row_count_equals_issues_with_duplicate_groups_expanded(result, tmp_path):
    path = tmp_path / "audit.csv"
    written = write_issues_csv(result, path, PORTAL, CONTACTS)
    rows = read_csv(path)[1]

    dup_issues = [i for i in result.issues if i.check == "possible_duplicates"]
    expected = (
        result.total - len(dup_issues) + sum(1 + len(i.details["related_ids"]) for i in dup_issues)
    )
    assert written == len(rows) == expected
    for check, count in result.counts.items():
        if check != "possible_duplicates":
            assert sum(r["check"] == check for r in rows) == count


def test_duplicate_groups_one_row_per_contact_with_shared_group_id(result):
    rows = [r for r in build_rows(result, PORTAL, CONTACTS) if r["check"] == "possible_duplicates"]
    groups = {}
    for r in rows:
        groups.setdefault(r["group_id"], []).append(r)

    assert {gid: sorted(r["record_id"] for r in rs) for gid, rs in groups.items()} == {
        "dup-1": ["1", "2", "3"],
        "dup-2": ["4", "5"],
    }
    assert {r["name"] for r in groups["dup-1"]} == {"Emma Halvorsen", "Е. Гальворсен"}
    assert all("group of 3 contacts" in r["details"] for r in groups["dup-1"])
    assert "same name and company" in groups["dup-2"][0]["details"]
    other = [r for r in build_rows(result, PORTAL, CONTACTS) if r["check"] != "possible_duplicates"]
    assert all(r["group_id"] == "" for r in other)


def test_record_types_and_hubspot_urls(result):
    rows = build_rows(result, PORTAL, CONTACTS)
    stale = next(r for r in rows if r["check"] == "stale_deals")
    owner = next(r for r in rows if r["check"] == "contacts_without_owner")

    assert stale["record_type"] == "deal"
    assert stale["hubspot_url"] == f"https://app.hubspot.com/contacts/{PORTAL}/record/0-3/d1"
    assert stale["details"] == "stage 'Qualified To Buy' for 45 days (limit 30)"
    assert owner["record_type"] == "contact"
    assert owner["hubspot_url"] == f"https://app.hubspot.com/contacts/{PORTAL}/record/0-1/6"


def test_no_email_addresses_anywhere(result, tmp_path):
    path = tmp_path / "audit.csv"
    write_issues_csv(result, path, PORTAL, CONTACTS)
    text = path.read_text(encoding="utf-8-sig")
    assert "@" not in text
    assert EMAIL_RE.search(text) is None


def test_works_without_portal_id(result, tmp_path):
    path = tmp_path / "audit.csv"
    write_issues_csv(result, path, None, CONTACTS)
    rows = read_csv(path)[1]
    assert rows and all(r["hubspot_url"] == "" for r in rows)


def test_works_without_contacts_lookup(result):
    rows = build_rows(result, None)  # other duplicate members just have no name
    assert {r["record_id"] for r in rows if r["group_id"] == "dup-1"} == {"1", "2", "3"}


def test_zero_issues_gives_header_only(tmp_path):
    clean = run_all_checks([contact("1", "Emma", "Halvorsen", "e@x.com")], [], now=NOW)
    path = tmp_path / "audit.csv"
    assert write_issues_csv(clean, path) == 0
    assert read_csv(path)[1] == []


# ---- formula injection ----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('=HYPERLINK("http://evil")', '\'=HYPERLINK("http://evil")'),
        ("+1+1", "'+1+1"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("\tcmd", "'\tcmd"),
        ("Emma", "Emma"),
        ("", ""),
        (None, ""),
        ("a=b", "a=b"),
    ],
)
def test_safe_cell(value, expected):
    assert safe_cell(value) == expected


def test_formula_names_are_escaped_in_file(tmp_path):
    evil = run_all_checks(
        [
            contact("1", "=cmd|' /C calc'!A0", "", "x@y.com", owner=None),
            contact("2", "@SUM(1)", "+x", "z@y.com", owner=None),
        ],
        [deal("d1", "-10+20", "Contract Sent", 40)],
        stale_days=30,
        now=NOW,
    )
    path = tmp_path / "audit.csv"
    write_issues_csv(evil, path)
    names = [r["name"] for r in read_csv(path)[1]]
    assert "'=cmd|' /C calc'!A0" in names
    assert "'@SUM(1) +x" in names
    assert "'-10+20" in names
    assert not any(n[:1] in "=+-@" for n in names)


# ---- settings ---------------------------------------------------------------------


def test_portal_id_optional_and_numeric(monkeypatch):
    assert load_portal_id() is None
    monkeypatch.setenv("HUBSPOT_PORTAL_ID", " 147258369 ")
    assert load_portal_id() == "147258369"
    monkeypatch.setenv("HUBSPOT_PORTAL_ID", "abc")
    with pytest.raises(ConfigError, match="HUBSPOT_PORTAL_ID"):
        load_portal_id()


# ---- Telegram sendDocument ------------------------------------------------------


@pytest.fixture
def notifier():
    return TelegramNotifier(TOKEN, CHAT, sleep=lambda _s: None)


@pytest.fixture
def csv_file(tmp_path):
    path = tmp_path / "crm_audit.csv"
    path.write_bytes("﻿check,name\r\nstale_deals,Тарас\r\n".encode())
    return path


@respx.mock
def test_send_document_is_multipart_with_file_and_caption(notifier, csv_file):
    route = respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    notifier.send_document(csv_file, "📎 Full list of issues as CSV: 1 row.")

    request = route.calls[0].request
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.content
    assert b'name="chat_id"' in body and CHAT.encode() in body
    assert b'name="caption"' in body and "📎 Full list".encode() in body
    assert b'name="document"; filename="crm_audit.csv"' in body
    assert csv_file.read_bytes() in body


@respx.mock
def test_send_document_retries_429_with_same_file(csv_file):
    pauses = []
    route = respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
        side_effect=[
            httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 4}}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    TelegramNotifier(TOKEN, CHAT, sleep=pauses.append).send_document(csv_file, "x")
    assert pauses == [4.0]
    assert route.call_count == 2
    assert csv_file.read_bytes() in route.calls[1].request.content


@respx.mock
def test_send_document_errors_hide_token(notifier, csv_file):
    respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
        return_value=httpx.Response(
            401, json={"ok": False, "description": f"Unauthorized for {TOKEN}"}
        )
    )
    with pytest.raises(TelegramError) as exc_info:
        notifier.send_document(csv_file, "x")
    assert TOKEN not in str(exc_info.value)
    assert exc_info.value.__cause__ is None


@respx.mock
def test_send_document_timeout_hides_token(notifier, csv_file):
    respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
        side_effect=httpx.ReadTimeout(f"timeout {API_URL}/bot{TOKEN}/sendDocument")
    )
    with pytest.raises(TelegramError, match="timeout") as exc_info:
        notifier.send_document(csv_file, "x")
    assert TOKEN not in str(exc_info.value)


def test_send_document_validates_before_sending(notifier, tmp_path, csv_file):
    with pytest.raises(ValueError, match="not found"):
        notifier.send_document(tmp_path / "missing.csv", "x")
    with pytest.raises(ValueError, match="1024"):
        notifier.send_document(csv_file, "x" * 1025)


# ---- CLI --------------------------------------------------------------------------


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
def fake_crm(monkeypatch):
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", FakeHubSpot)


@respx.mock
def test_cli_dry_run_writes_local_csv_and_sends_nothing(fake_crm, tmp_path):
    telegram = respx.route(url__startswith=API_URL)
    assert cli.main(["run", "--dry-run"]) == 0
    assert telegram.call_count == 0
    rows = read_csv(tmp_path / "crm_audit.csv")[1]  # tests run inside tmp_path
    assert len(rows) > 0


@respx.mock
def test_cli_dry_run_no_csv_writes_nothing(fake_crm, tmp_path):
    assert cli.main(["run", "--dry-run", "--no-csv"]) == 0
    assert not (tmp_path / "crm_audit.csv").exists()


@respx.mock
def test_cli_sends_report_then_csv_from_temp_dir(fake_crm, monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    monkeypatch.setenv("HUBSPOT_PORTAL_ID", PORTAL)
    message = respx.post(f"{API_URL}/bot{TOKEN}/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    document = respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    assert cli.main(["run", "--lang", "en"]) == 0

    assert message.call_count == 1 and document.call_count == 1
    assert "CRM audit" in json.loads(message.calls[0].request.content)["text"]
    body = document.calls[0].request.content
    assert b"Full list of issues as CSV: 9 rows." in body
    assert f"/contacts/{PORTAL}/record/0-3/d1".encode() in body
    assert b"@" not in body  # no email addresses in caption, form fields or the CSV
    assert not (tmp_path / "crm_audit.csv").exists()  # nothing left in the working dir


@respx.mock
def test_cli_no_csv_sends_only_the_report(fake_crm, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    message = respx.post(f"{API_URL}/bot{TOKEN}/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    document = respx.post(f"{API_URL}/bot{TOKEN}/sendDocument")

    assert cli.main(["run", "--no-csv"]) == 0
    assert message.call_count == 1 and document.call_count == 0
