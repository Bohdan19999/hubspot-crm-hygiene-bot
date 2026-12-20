"""Personal reports: each owner gets their own records. All names and IDs are made up."""

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx

from crm_hygiene import cli
from crm_hygiene.checks import run_all_checks
from crm_hygiene.config import ConfigError, load_owner_routes, parse_owner_routes
from crm_hygiene.models import Contact, Deal, Owner
from crm_hygiene.owner_reports import (
    build_owner_report,
    delivery_note,
    mask_chat,
    resolve_routes,
    split_by_owner,
)
from crm_hygiene.telegram_notifier import API_URL

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
TOKEN = "123456:TEST-secret-bot-token"
SHARED_CHAT = "-1009999999999"
OLENA_CHAT = "200000001"
TARAS_CHAT = "200000002"

OWNERS = [
    Owner("101", "Olena Demo", "olena.demo@example.com"),
    Owner("102", "Taras Demo", "taras.demo@example.com"),
    Owner("103", "Iryna Demo", "iryna.demo@example.com"),
]


def contact(id_, owner=None, **kw):
    fields = {
        "first_name": "Test",
        "last_name": f"Person{id_}",
        "email": f"p{id_}@example.com",
        "company": "Acme",
        "lifecycle_stage": "lead",
        "owner_id": owner,
    }
    return Contact(id=id_, **(fields | kw))


CONTACTS = [
    contact("c1", "101", email=None),  # Olena: no email
    contact("c2", "101", company=None),  # Olena: no company
    contact("c3", "102", lifecycle_stage=None),  # Taras: no lifecycle stage
    contact("c4", "103", company=None),  # Iryna: no route
    contact("c5", None),  # no owner: shared report only
    contact("c6", "999", company=None),  # deactivated owner
]
DEALS = [
    Deal("d1", "Old deal", None, "Proposal", "Sales", NOW - timedelta(days=60), "102"),
    Deal("d2", "Orphan deal", None, "Proposal", "Sales", NOW - timedelta(days=60), "999"),
]
DEACTIVATED = [Owner("999", "Gone Demo", None)]


@pytest.fixture
def result():
    return run_all_checks(CONTACTS, DEALS, 30, NOW, deactivated_owners=DEACTIVATED, activities={})


# ---- config -------------------------------------------------------------------------


def test_parse_owner_routes_accepts_ids_emails_and_separators():
    routes = parse_owner_routes(" 101=200000001, Olena.Demo@Example.com = -100123 ;\n102=@demo_ch ")
    assert routes == {
        "101": "200000001",
        "olena.demo@example.com": "-100123",
        "102": "@demo_ch",
    }


@pytest.mark.parametrize("bad", ["101", "101=", "anna=123", "101=12ab", "=123"])
def test_parse_owner_routes_rejects_bad_pairs(bad):
    with pytest.raises(ConfigError):
        parse_owner_routes(bad)


def test_load_owner_routes_reads_file_and_env_wins(monkeypatch, tmp_path):
    path = tmp_path / "routes.json"
    path.write_text(json.dumps({"_comment": "x", "101": "1", "102": "2"}), encoding="utf-8")
    monkeypatch.setenv("OWNER_ROUTES_FILE", str(path))
    monkeypatch.setenv("OWNER_ROUTES", "102=3")
    assert load_owner_routes() == {"101": "1", "102": "3"}


def test_load_owner_routes_empty_when_unset():
    assert load_owner_routes() == {}


def test_load_owner_routes_missing_file(monkeypatch):
    monkeypatch.setenv("OWNER_ROUTES_FILE", "nope.json")
    with pytest.raises(ConfigError, match="not found"):
        load_owner_routes()


# ---- routing ------------------------------------------------------------------------


def test_resolve_routes_by_id_and_email_and_reports_unknown():
    chats, unknown = resolve_routes(
        {"101": "1", "taras.demo@example.com": "2", "ghost@example.com": "3", "555": "4"},
        OWNERS,
    )
    assert chats == {"101": "1", "102": "2"}
    assert unknown == ["555", "ghost@example.com"]


def test_id_route_wins_over_email_route():
    chats, _ = resolve_routes({"olena.demo@example.com": "email", "101": "id"}, OWNERS)
    assert chats == {"101": "id"}


def test_issues_carry_active_owner_only(result):
    owners = {i.record_id: i.owner_id for i in result.issues}
    assert owners["c1"] == "101" and owners["d1"] == "102"
    assert owners["c5"] is None  # no owner
    assert owners["c6"] is None  # contact of a deactivated owner
    assert {i.owner_id for i in result.issues if i.record_id == "d2"} == {None}


def test_split_by_owner(result):
    split = split_by_owner(result, {"101": OLENA_CHAT, "102": TARAS_CHAT}, OWNERS)

    by_owner = {r.owner_id: r for r in split.reports}
    assert set(by_owner) == {"101", "102"}
    assert {i.record_id for i in by_owner["101"].result.issues} == {"c1", "c2"}
    assert {i.record_id for i in by_owner["102"].result.issues} == {"c3", "d1"}
    assert by_owner["101"].chat_id == OLENA_CHAT
    assert by_owner["101"].result.counts["contacts_missing_email"] == 1
    assert by_owner["101"].result.by_severity == {"high": 1, "medium": 0, "low": 1}
    # Iryna (no route) and the deactivated owner's contact stay in the shared report only.
    assert split.unrouted_owner_ids == ["103"]
    assert result.total == 10  # the shared result is untouched


def test_owner_without_issues_gets_no_report(result):
    split = split_by_owner(result, {"101": OLENA_CHAT}, [*OWNERS, Owner("104", "Calm", None)])
    assert [r.owner_id for r in split.reports] == ["101"]


# ---- texts --------------------------------------------------------------------------


def test_owner_report_lists_only_own_records(result):
    split = split_by_owner(result, {"102": TARAS_CHAT}, OWNERS)
    text = build_owner_report(split.reports[0], today=date(2026, 12, 20), lang="en")

    assert "Your records to fix · 20.12.2026" in text
    assert "Taras Demo, you have <b>2 records</b> with issues" in text
    assert "Old deal" in text and "(id c3)" in text
    assert "(id c1)" not in text and "Orphan deal" not in text
    assert "@" not in text  # no email addresses


def test_owner_report_ukrainian_and_escaped(result):
    owners = [Owner("101", "<b>Олена</b>", None)]
    split = split_by_owner(result, {"101": OLENA_CHAT}, owners)
    text = build_owner_report(split.reports[0], today=date(2026, 12, 20), lang="uk")
    assert "Ваші записи для виправлення" in text
    assert "&lt;b&gt;Олена&lt;/b&gt;, у вас <b>2 записи</b>" in text


def test_delivery_note():
    assert delivery_note(2, 0, "en") == "📬 Personal lists sent to 2 owners."
    assert "Власників без налаштованого чату: 3" in delivery_note(1, 3, "uk")


def test_mask_chat():
    assert mask_chat("-1001234567890") == "***7890"
    assert mask_chat("@demo_channel") == "@demo_channel"


# ---- CLI ----------------------------------------------------------------------------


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
        return DEACTIVATED

    def get_deal_activities(self, deal_ids):
        return {}

    def get_owners(self):
        return OWNERS


@pytest.fixture
def fake_crm(monkeypatch):
    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", FakeHubSpot)
    monkeypatch.setenv("OWNER_ROUTES", f"101={OLENA_CHAT},taras.demo@example.com={TARAS_CHAT}")


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", SHARED_CHAT)
    with respx.mock:
        yield {
            "message": respx.post(f"{API_URL}/bot{TOKEN}/sendMessage").mock(
                return_value=httpx.Response(200, json={"ok": True})
            ),
            "document": respx.post(f"{API_URL}/bot{TOKEN}/sendDocument").mock(
                return_value=httpx.Response(200, json={"ok": True})
            ),
        }


def _texts_by_chat(route):
    out = {}
    for call in route.calls:
        body = json.loads(call.request.content)
        out.setdefault(body["chat_id"], []).append(body["text"])
    return out


def test_cli_sends_shared_report_then_one_per_owner(fake_crm, telegram, capsys):
    assert cli.main(["run", "--lang", "en", "--no-csv"]) == 0

    texts = _texts_by_chat(telegram["message"])
    assert set(texts) == {SHARED_CHAT, OLENA_CHAT, TARAS_CHAT}
    shared = "\n".join(texts[SHARED_CHAT])
    assert "CRM audit" in shared
    assert "Personal lists sent to 2 owners. Owners with no chat set up: 1;" in shared
    assert "(id c1)" in texts[OLENA_CHAT][0] and "(id c3)" not in texts[OLENA_CHAT][0]
    assert "Old deal" in texts[TARAS_CHAT][0]
    assert telegram["document"].call_count == 0
    assert "Personal reports sent: 2 of 2." in capsys.readouterr().out


def test_cli_sends_each_owner_their_own_csv(fake_crm, telegram):
    assert cli.main(["run", "--lang", "en"]) == 0

    docs = [call.request.content for call in telegram["document"].calls]
    assert len(docs) == 3  # shared + 2 owners
    olena = next(d for d in docs if f'name="chat_id"\r\n\r\n{OLENA_CHAT}'.encode() in d)
    assert b"Your records as CSV: 2 rows." in olena
    assert b",c1," in olena and b",c3," not in olena


def test_cli_one_failing_owner_does_not_stop_the_others(fake_crm, telegram, capsys):
    def reply(request):
        if json.loads(request.content)["chat_id"] == OLENA_CHAT:
            return httpx.Response(403, json={"ok": False, "description": "Forbidden: blocked"})
        return httpx.Response(200, json={"ok": True})

    telegram["message"].mock(side_effect=reply)

    assert cli.main(["run", "--no-csv"]) == 1

    assert TARAS_CHAT in _texts_by_chat(telegram["message"])
    out = capsys.readouterr()
    assert "Personal reports sent: 1 of 2." in out.out
    assert "owner 101" in out.err and TOKEN not in out.err


def test_cli_dry_run_prints_personal_reports_and_sends_nothing(fake_crm, capsys):
    with respx.mock:
        telegram = respx.route(url__startswith=API_URL)
        assert cli.main(["run", "--dry-run", "--no-csv", "--lang", "en"]) == 0
        assert telegram.call_count == 0

    out = capsys.readouterr()
    assert out.out.count("Your records to fix") == 2
    assert "Personal lists sent to 2 owners." in out.out
    assert "-> chat ***0001" in out.err
    assert OLENA_CHAT not in out.err


def test_cli_no_owner_reports_flag(fake_crm, telegram):
    assert cli.main(["run", "--no-csv", "--no-owner-reports"]) == 0
    assert set(_texts_by_chat(telegram["message"])) == {SHARED_CHAT}


def test_cli_without_routes_does_not_fetch_owners(fake_crm, telegram, monkeypatch):
    monkeypatch.delenv("OWNER_ROUTES")
    monkeypatch.setattr(FakeHubSpot, "get_owners", lambda self: pytest.fail("not needed"))
    assert cli.main(["run", "--no-csv"]) == 0
    shared = "\n".join(_texts_by_chat(telegram["message"])[SHARED_CHAT])
    assert "Personal lists" not in shared
