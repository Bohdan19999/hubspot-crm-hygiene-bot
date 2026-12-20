"""Duplicates come first and show what history each record has."""

import json
from datetime import UTC, date, datetime

import httpx
import pytest
import respx

from crm_hygiene import cli
from crm_hygiene.audit import run_audit
from crm_hygiene.checks import CHECK_NAMES, possible_duplicates, run_all_checks
from crm_hygiene.connectors.hubspot_client import BASE_URL, HubSpotClient, HubSpotError
from crm_hygiene.csv_export import build_rows
from crm_hygiene.models import Contact, ContactHistory
from crm_hygiene.report import MAX_GROUP_MEMBERS, build_report
from crm_hygiene.telegram_notifier import API_URL

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
LAST = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
ASSOCIATIONS = f"{BASE_URL}/crm/v4/associations"


def contact(id_, first="Emma", email=None, last_activity_at=None):
    return Contact(
        id_, first, "Halvorsen", email, "Kestrel Analytics", "lead", "1", last_activity_at
    )


PAIR = [contact("1", email="a@example.com"), contact("2", email="b@example.com")]
RICH = ContactHistory(deals=2, notes=3, meetings=1, tasks=0, last_activity_at=LAST)


@pytest.fixture
def client():
    with HubSpotClient("test-token", sleep=lambda _s: None) as c:
        yield c


def linked(from_id, *to_ids, after=None):
    row = {"from": {"id": from_id}, "to": [{"toObjectId": i} for i in to_ids]}
    return {**row, "paging": {"next": {"after": after}}} if after else row


def mock_associations(**by_kind):
    """Mock contact associations: every kind not given answers with no results."""
    return {
        kind: respx.post(f"{ASSOCIATIONS}/contacts/{kind}/batch/read").mock(
            return_value=httpx.Response(200, json={"results": by_kind.get(kind, [])})
        )
        for kind in ("deals", "notes", "meetings", "tasks")
    }


# ---- check ----------------------------------------------------------------------


def test_record_with_more_history_is_the_suggested_main_one():
    [issue] = possible_duplicates(PAIR, {"2": RICH})
    assert issue.details["main_id"] == "2"
    assert issue.details["histories"] == {"1": ContactHistory(), "2": RICH}


def test_deals_outweigh_other_activity():
    histories = {"1": ContactHistory(deals=1), "2": ContactHistory(notes=50)}
    [issue] = possible_duplicates(PAIR, histories)
    assert issue.details["main_id"] == "1"


def test_last_activity_breaks_a_tie():
    histories = {"1": ContactHistory(deals=1), "2": ContactHistory(deals=1, last_activity_at=LAST)}
    [issue] = possible_duplicates(PAIR, histories)
    assert issue.details["main_id"] == "2"


def test_no_main_record_when_histories_are_equal():
    [issue] = possible_duplicates(PAIR, {})
    assert issue.details["main_id"] is None


# ---- report and CSV -------------------------------------------------------------


def test_duplicates_are_first_in_report_and_csv():
    people = [contact("9", "Nobody"), *PAIR]  # id 9 has no email: also a "high" issue
    result = run_all_checks(people, [], now=NOW, histories={"2": RICH})
    text = build_report(result, 30, today=TODAY)

    assert CHECK_NAMES[0] == "possible_duplicates"
    assert text.index("Possible duplicate contacts") < text.index("Contacts without email")
    assert [r["check"] for r in build_rows(result, None, people)][:3] == [
        "possible_duplicates",
        "possible_duplicates",
        "contacts_missing_email",
    ]


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        (
            "en",
            [
                (
                    "   ◦ id 2: deals: 2 · notes: 3 · meetings: 1 · tasks: 0 · "
                    "last activity: 10.12.2026 ⭐ suggested main record"
                ),
                "   ◦ id 1: deals: 0 · notes: 0 · meetings: 0 · tasks: 0 · last activity: none",
            ],
        ),
        (
            "uk",
            [
                (
                    "   ◦ id 2: угоди: 2 · нотатки: 3 · зустрічі: 1 · задачі: 0 · "
                    "остання активність: 10.12.2026 ⭐ імовірно головний"
                ),
                (
                    "   ◦ id 1: угоди: 0 · нотатки: 0 · зустрічі: 0 · задачі: 0 · "
                    "остання активність: немає"
                ),
            ],
        ),
    ],
)
def test_report_shows_history_of_both_records(lang, expected):
    result = run_all_checks(PAIR, [], now=NOW, histories={"2": RICH})
    lines = build_report(result, 30, today=TODAY, lang=lang).splitlines()
    assert [line for line in lines if "◦" in line] == expected


def test_csv_details_show_each_records_own_history():
    result = run_all_checks(PAIR, [], now=NOW, histories={"2": RICH})
    details = {r["record_id"]: r["details"] for r in build_rows(result, None, PAIR)}
    assert "deals: 0" in details["1"] and "main record" not in details["1"]
    assert "deals: 2 · notes: 3" in details["2"]
    assert details["2"].endswith("suggested main record")


def test_large_group_is_shortened_in_the_report_but_complete_in_csv():
    people = [contact(str(i), email=f"c{i}@example.com") for i in range(20)]
    result = run_all_checks(people, [], now=NOW, histories={"19": RICH})
    text = build_report(result, 30, today=TODAY)
    history = [line for line in text.splitlines() if "◦" in line]
    assert len(history) == MAX_GROUP_MEMBERS
    assert "id 19:" in history[0]  # the main record is never hidden
    assert "…and 15 more" in text
    assert len(build_rows(result, None, people)) == 20


# ---- HubSpot client ---------------------------------------------------------------


@respx.mock
def test_histories_are_counted_from_batch_associations(client):
    routes = mock_associations(
        deals=[linked("1", 10, 11)], notes=[linked("2", 20)], tasks=[linked("1", 30, 30)]
    )
    people = [contact("1", last_activity_at=LAST), contact("2"), contact("3")]

    assert client.get_contact_histories(people) == {
        "1": ContactHistory(deals=2, tasks=1, last_activity_at=LAST),
        "2": ContactHistory(notes=1),
        "3": ContactHistory(),
    }
    assert all(route.call_count == 1 for route in routes.values())  # not one per contact
    assert json.loads(routes["deals"].calls[0].request.content) == {
        "inputs": [{"id": "1"}, {"id": "2"}, {"id": "3"}]
    }


@respx.mock
def test_association_pages_are_followed(client):
    routes = mock_associations()
    routes["notes"].mock(
        side_effect=[
            httpx.Response(200, json={"results": [linked("1", 1, 2, after="abc")]}),
            httpx.Response(200, json={"results": [linked("1", 3)]}),
        ]
    )
    histories = client.get_contact_histories([contact("1")])
    assert histories["1"].notes == 3
    second = json.loads(routes["notes"].calls[1].request.content)
    assert second == {"inputs": [{"id": "1", "after": "abc"}]}


@respx.mock
def test_associations_are_requested_in_batches_of_1000(client):
    routes = mock_associations()
    client.get_contact_histories([contact(str(i)) for i in range(1001)])
    sizes = [len(json.loads(c.request.content)["inputs"]) for c in routes["deals"].calls]
    assert sizes == [1000, 1]


@respx.mock
def test_records_without_associations_are_not_an_error(client):
    mock_associations()
    respx.post(f"{ASSOCIATIONS}/contacts/deals/batch/read").mock(
        return_value=httpx.Response(
            207, json={"results": [], "errors": [{"category": "OBJECT_NOT_FOUND"}]}
        )
    )
    assert client.get_contact_histories([contact("1")]) == {"1": ContactHistory()}


@respx.mock
def test_other_batch_errors_are_reported(client):
    mock_associations()
    respx.post(f"{ASSOCIATIONS}/contacts/deals/batch/read").mock(
        return_value=httpx.Response(
            207, json={"results": [], "errors": [{"category": "INTERNAL", "message": "boom"}]}
        )
    )
    with pytest.raises(HubSpotError, match="boom"):
        client.get_contact_histories([contact("1")])


@respx.mock
def test_no_contacts_means_no_requests(client):
    assert client.get_contact_histories([]) == {}
    assert respx.calls.call_count == 0


@respx.mock
def test_batch_read_is_retried_after_429():
    pauses = []
    routes = mock_associations()
    routes["deals"].mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(200, json={"results": [linked("1", 10)]}),
        ]
    )
    with HubSpotClient("test-token", sleep=pauses.append) as client:
        assert client.get_contact_histories([contact("1")])["1"].deals == 1
    assert pauses == [3.0]


def test_client_refuses_to_post_anywhere_but_batch_read(client):
    with pytest.raises(ValueError, match="read-only"):
        client._batch_read("/crm/v3/objects/contacts", {})


# ---- whole run ----------------------------------------------------------------------


def mock_crm(people):
    contacts = [
        {
            "id": c.id,
            "properties": {
                "firstname": c.first_name,
                "lastname": c.last_name,
                "email": c.email,
                "company": c.company,
                "lifecyclestage": "lead",
                "hubspot_owner_id": "1",
                "notes_last_updated": "2026-12-10T09:00:00Z" if c.id == "2" else None,
            },
        }
        for c in people
    ]
    respx.get(f"{BASE_URL}/crm/v3/objects/contacts").respond(json={"results": contacts})
    respx.get(f"{BASE_URL}/crm/v3/pipelines/deals").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/objects/deals").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/objects/companies").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/owners").respond(json={"results": []})


@respx.mock
def test_audit_reads_history_only_for_duplicates(client):
    mock_crm([*PAIR, contact("3", "Taras", email="c@example.com")])
    routes = mock_associations(deals=[linked("2", 10)])

    result, contacts = run_audit(client, now=NOW)

    assert len(contacts) == 3
    assert json.loads(routes["deals"].calls[0].request.content) == {
        "inputs": [{"id": "1"}, {"id": "2"}]
    }
    [issue] = result.issues
    assert issue.details["main_id"] == "2"
    assert issue.details["histories"]["2"] == ContactHistory(deals=1, last_activity_at=LAST)


@respx.mock
def test_cli_sends_a_long_report_in_several_messages(monkeypatch):
    class FakeHubSpot:
        def __init__(self, _token): ...
        def __enter__(self):
            return self

        def __exit__(self, *a): ...
        def get_contacts(self):
            return [Contact(str(i), "&" * 100, str(i), None, None, None, None) for i in range(5)]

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

    monkeypatch.setattr(cli, "load_hubspot_token", lambda: "x")
    monkeypatch.setattr(cli, "HubSpotClient", FakeHubSpot)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:test")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    route = respx.post(f"{API_URL}/bot123:test/sendMessage").respond(json={"ok": True})

    assert cli.main(["run", "--no-csv"]) == 0

    texts = [json.loads(c.request.content)["text"] for c in route.calls]
    assert len(texts) > 1
    assert "CRM audit" in texts[0] and "only reads the CRM" in texts[-1]
    assert all(len(text) <= 4096 for text in texts)
