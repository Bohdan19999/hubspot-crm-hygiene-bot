"""Records that still belong to a deactivated HubSpot user."""

from datetime import UTC, date, datetime

import httpx
import pytest
import respx

from crm_hygiene.audit import run_audit
from crm_hygiene.checks import Severity, contacts_without_owner, deactivated_owner, run_all_checks
from crm_hygiene.connectors.hubspot_client import (
    BASE_URL,
    HubSpotClient,
    HubSpotPermissionError,
)
from crm_hygiene.csv_export import build_rows
from crm_hygiene.models import Company, Contact, Deal, Owner
from crm_hygiene.report import build_report

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
GONE = Owner("7", "Vira Former", "vira@example.com")


def contact(id_, owner):
    return Contact(id_, "Taras", f"Test{id_}", f"c{id_}@example.com", "Nordwave", "lead", owner)


def deal(id_, owner, stage="Contract Sent"):
    return Deal(id_, f"Deal {id_}", None, stage, "Sales Pipeline", NOW, owner)


CONTACTS = [contact("1", "7"), contact("2", "8"), contact("3", None)]
COMPANIES = [Company("10", "Nordwave", "7"), Company("11", "Oakline", "8")]
DEALS = [deal("20", "7"), deal("21", "8"), deal("22", None)]


@pytest.fixture
def client():
    with HubSpotClient("test-token", sleep=lambda _s: None) as c:
        yield c


# ---- check ----------------------------------------------------------------------


def test_flags_contacts_companies_and_deals_of_deactivated_owners():
    issues = deactivated_owner(CONTACTS, COMPANIES, DEALS, [GONE])
    assert [(i.record_type, i.record_id) for i in issues] == [
        ("deal", "20"),
        ("company", "10"),
        ("contact", "1"),
    ]
    assert {i.severity for i in issues} == {Severity.MEDIUM}
    assert all(i.details == {"owner": "Vira Former"} for i in issues)


def test_active_and_missing_owners_are_not_flagged():
    assert deactivated_owner(CONTACTS[1:], COMPANIES[1:], DEALS[1:], [GONE]) == []


def test_no_deactivated_owners_or_no_records():
    assert deactivated_owner(CONTACTS, COMPANIES, DEALS, []) == []
    assert deactivated_owner([], [], [], [GONE]) == []


def test_not_reported_twice_as_contact_without_owner():
    assert [i.record_id for i in contacts_without_owner(CONTACTS)] == ["3"]


def test_owner_known_only_by_email_is_shown_by_id():
    nameless = Owner("7", "vira@example.com", "vira@example.com")
    [issue] = deactivated_owner(CONTACTS, [], [], [nameless])
    assert issue.details["owner"] == "id 7"
    assert "@" not in issue.message


# ---- report and CSV -------------------------------------------------------------


@pytest.fixture
def result():
    return run_all_checks(CONTACTS, DEALS, now=NOW, companies=COMPANIES, deactivated_owners=[GONE])


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        (
            "en",
            [
                "Checked 3 contacts, 2 companies and 3 deals",
                "🟠 <b>Records with a deactivated owner: 3</b>",
                "• Deal 20 (id 20): deal, owner Vira Former",
                "• Nordwave (id 10): company, owner Vira Former",
                "• Taras Test1 (id 1): contact, owner Vira Former",
            ],
        ),
        (
            "uk",
            [
                "Перевірено 3 контакти, 2 компанії і 3 угоди",
                "🟠 <b>Записи з деактивованим власником: 3</b>",
                "• Deal 20 (id 20): угода, власник Vira Former",
                "• Nordwave (id 10): компанія, власник Vira Former",
                "• Taras Test1 (id 1): контакт, власник Vira Former",
            ],
        ),
    ],
)
def test_report_section(result, lang, expected):
    text = build_report(result, 30, today=TODAY, lang=lang)
    assert [line for line in expected if line not in text.splitlines()] == []
    assert "@" not in text


def test_owner_name_is_escaped_in_the_report():
    evil = Owner("7", "<b>Evil</b>", None)
    result = run_all_checks(CONTACTS, [], now=NOW, deactivated_owners=[evil])
    assert "owner &lt;b&gt;Evil&lt;/b&gt;" in build_report(result, 30, today=TODAY)


def test_csv_rows(result):
    rows = [r for r in build_rows(result, "123", CONTACTS) if r["check"] == "deactivated_owner"]
    assert [(r["record_type"], r["record_id"], r["name"]) for r in rows] == [
        ("deal", "20", "Deal 20"),
        ("company", "10", "Nordwave"),
        ("contact", "1", "Taras Test1"),
    ]
    assert {r["details"] for r in rows} == {"owner deactivated: Vira Former"}
    assert rows[1]["hubspot_url"] == "https://app.hubspot.com/contacts/123/record/0-2/10"


# ---- HubSpot client ---------------------------------------------------------------


@respx.mock
def test_deactivated_owners_are_requested_as_archived(client):
    route = respx.get(f"{BASE_URL}/crm/v3/owners").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "results": [{"id": "7", "firstName": "Vira", "lastName": "Former"}],
                    "paging": {"next": {"after": "x"}},
                },
            ),
            httpx.Response(200, json={"results": [{"id": "9", "email": "n@example.com"}]}),
        ]
    )
    assert [o.id for o in client.get_deactivated_owners()] == ["7", "9"]
    assert all(c.request.url.params["archived"] == "true" for c in route.calls)


@respx.mock
def test_get_companies(client):
    respx.get(f"{BASE_URL}/crm/v3/objects/companies").respond(
        json={
            "results": [
                {"id": "10", "properties": {"name": "Nordwave", "hubspot_owner_id": "7"}},
                {"id": "11", "properties": {"name": None, "hubspot_owner_id": ""}},
            ]
        }
    )
    assert client.get_companies() == [Company("10", "Nordwave", "7"), Company("11", None, None)]


@respx.mock
def test_missing_companies_scope_is_named_in_the_error(client):
    respx.get(f"{BASE_URL}/crm/v3/objects/companies").respond(403, json={"message": "no"})
    with pytest.raises(HubSpotPermissionError, match=r"crm\.objects\.companies\.read"):
        client.get_companies()


@respx.mock
def test_audit_passes_owners_and_companies_to_the_check(client):
    respx.get(f"{BASE_URL}/crm/v3/objects/contacts").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/objects/companies").respond(
        json={"results": [{"id": "10", "properties": {"name": "N", "hubspot_owner_id": "7"}}]}
    )
    respx.get(f"{BASE_URL}/crm/v3/pipelines/deals").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/objects/deals").respond(json={"results": []})
    respx.get(f"{BASE_URL}/crm/v3/owners").respond(json={"results": [{"id": "7"}]})

    result, _ = run_audit(client, now=NOW)

    assert result.counts["deactivated_owner"] == 1
    assert result.companies_checked == 1
