"""Next actions (future meetings and open tasks) and the priority of stale deals."""

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx

from crm_hygiene.audit import run_audit
from crm_hygiene.checks import next_action_at, run_all_checks, stale_deals
from crm_hygiene.connectors.hubspot_client import BASE_URL, HubSpotClient
from crm_hygiene.csv_export import COLUMNS, build_rows
from crm_hygiene.models import Activity, Contact, Deal, Owner
from crm_hygiene.report import build_report

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
NEXT_WEEK = NOW + timedelta(days=7)
YESTERDAY = NOW - timedelta(days=1)


def deal(id_, owner="1", days_ago=45, stage="Contract Sent"):
    entered = NOW - timedelta(days=days_ago)
    return Deal(id_, f"Deal {id_}", None, stage, "Sales Pipeline", entered, owner)


def planned(at=NEXT_WEEK):
    return [Activity(at=at, is_open=True)]


@pytest.fixture
def client():
    with HubSpotClient("test-token", sleep=lambda _s: None) as c:
        yield c


# ---- next action ----------------------------------------------------------------


def test_next_action_is_the_nearest_future_one():
    later = NOW + timedelta(days=20)
    activities = [*planned(later), *planned(), *planned(YESTERDAY)]
    assert next_action_at(activities, NOW) == NEXT_WEEK


@pytest.mark.parametrize(
    "activities",
    [
        [],
        planned(YESTERDAY),  # overdue task or past meeting
        planned(NOW),
        planned(None),  # task without a due date
        [Activity(at=NEXT_WEEK, is_open=False)],  # completed or cancelled
    ],
)
def test_no_next_action(activities):
    assert next_action_at(activities, NOW) is None


# ---- priority -------------------------------------------------------------------


def test_stale_deals_are_sorted_by_priority_then_age():
    deals = [
        deal("planned", days_ago=300),
        deal("planned_no_owner", owner=None, days_ago=200),
        deal("owned", days_ago=40),
        deal("owned_older", days_ago=50),
        deal("orphan", owner=None, days_ago=31),
    ]
    activities = {"planned": planned(), "planned_no_owner": planned()}
    issues = stale_deals(deals, 30, NOW, activities)
    assert [(i.record_id, i.details["priority"]) for i in issues] == [
        ("orphan", 1),
        ("owned_older", 2),
        ("owned", 2),
        ("planned", 3),
        ("planned_no_owner", 3),
    ]


def test_deactivated_owner_counts_as_no_owner():
    result = run_all_checks(
        [],
        [deal("d1", owner="7")],
        30,
        NOW,
        activities={},
        deactivated_owners=[Owner("7", "V", None)],
    )
    [issue] = [i for i in result.issues if i.check == "stale_deals"]
    assert issue.details["priority"] == 1


def test_fresh_and_closed_deals_are_still_skipped():
    deals = [deal("fresh", days_ago=5), deal("won", stage="Closed Won")]
    assert stale_deals(deals, 30, NOW, {}) == []
    assert stale_deals([], 30, NOW, {}) == []


# ---- report and CSV -------------------------------------------------------------


@pytest.fixture
def result():
    deals = [deal("d3"), deal("d2"), deal("d1", owner=None)]
    people = [
        Contact("1", "Emma", "Test", "a@example.com", "Nordwave", "lead", "1"),
        Contact("2", "Emma", "Test", "b@example.com", "Nordwave", "lead", None),
    ]
    return run_all_checks(people, deals, 30, NOW, activities={"d3": planned()})


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        (
            "en",
            [
                "• Deal d1 (id d1): “Contract Sent”, 45 days, no active owner, no next action",
                "• Deal d2 (id d2): “Contract Sent”, 45 days, no next action",
                "• Deal d3 (id d3): “Contract Sent”, 45 days, next action 21.12.2026",
            ],
        ),
        (
            "uk",
            [
                (
                    "• Deal d1 (id d1): «Contract Sent», 45 днів, без активного власника, "
                    "без наступної дії"
                ),
                "• Deal d2 (id d2): «Contract Sent», 45 днів, без наступної дії",
                "• Deal d3 (id d3): «Contract Sent», 45 днів, наступна дія 21.12.2026",
            ],
        ),
    ],
)
def test_report_lists_urgent_deals_first(result, lang, expected):
    lines = build_report(result, 30, today=TODAY, lang=lang).splitlines()
    assert [line for line in lines if "Deal d" in line] == expected


def test_csv_columns(result):
    assert COLUMNS[-3:] == ["has_next_action", "next_action_date", "priority"]
    values = {
        (r["check"], r["record_id"]): (r["has_next_action"], r["next_action_date"], r["priority"])
        for r in build_rows(result)
    }
    assert values == {
        ("possible_duplicates", "1"): ("", "", "1"),
        ("possible_duplicates", "2"): ("", "", "1"),
        ("stale_deals", "d1"): ("no", "", "1"),
        ("stale_deals", "d2"): ("no", "", "2"),
        ("stale_deals", "d3"): ("yes", "2026-12-21", "3"),
        ("contacts_without_owner", "2"): ("", "", ""),
    }


# ---- HubSpot client ---------------------------------------------------------------


def mock_activities(links, objects):
    """links: {kind: {deal_id: [ids]}}, objects: {kind: {id: properties}}."""
    routes = {}
    for kind in ("meetings", "tasks"):
        rows = [
            {"from": {"id": deal_id}, "to": [{"toObjectId": int(i)} for i in ids]}
            for deal_id, ids in links.get(kind, {}).items()
        ]
        routes[f"deals/{kind}"] = respx.post(
            f"{BASE_URL}/crm/v4/associations/deals/{kind}/batch/read"
        ).respond(json={"results": rows})
        found = [{"id": i, "properties": p} for i, p in objects.get(kind, {}).items()]
        routes[kind] = respx.post(f"{BASE_URL}/crm/v3/objects/{kind}/batch/read").respond(
            json={"results": found}
        )
    return routes


@respx.mock
def test_meetings_and_tasks_are_mapped(client):
    at = "2026-12-21T12:00:00Z"
    mock_activities(
        {"meetings": {"1": ["10", "11", "12"]}, "tasks": {"1": ["20", "21"], "2": ["20", "99"]}},
        {
            "meetings": {
                "10": {"hs_meeting_start_time": at, "hs_meeting_outcome": "SCHEDULED"},
                "11": {"hs_meeting_start_time": at, "hs_meeting_outcome": "CANCELED"},
                "12": {"hs_meeting_start_time": None, "hs_timestamp": at},
            },
            "tasks": {
                "20": {"hs_timestamp": at, "hs_task_status": "NOT_STARTED"},
                "21": {"hs_timestamp": at, "hs_task_status": "COMPLETED"},
            },
        },
    )
    open_, done = Activity(NEXT_WEEK, True), Activity(NEXT_WEEK, False)
    assert client.get_deal_activities(["1", "2", "3"]) == {
        "1": [open_, done, open_, open_, done],
        "2": [open_],  # task 99 was deleted in the meantime
        "3": [],
    }


@respx.mock
def test_activities_are_read_once_and_in_batches_of_100(client):
    ids = [str(i) for i in range(150)]
    routes = mock_activities({"tasks": {"1": ids, "2": ids}}, {})
    client.get_deal_activities(["1", "2"])
    sizes = [len(json.loads(c.request.content)["inputs"]) for c in routes["tasks"].calls]
    assert sizes == [100, 50]
    assert routes["deals/tasks"].call_count == 1
    assert routes["meetings"].call_count == 0  # nothing linked, nothing to read


@respx.mock
def test_no_deals_means_no_requests(client):
    assert client.get_deal_activities([]) == {}
    assert respx.calls.call_count == 0


@respx.mock
def test_audit_asks_for_activities_of_stale_deals_only(client):
    def raw(id_, entered, stage="sent"):
        props = {"dealname": id_, "dealstage": stage, "hs_v2_date_entered_" + stage: entered}
        return {"id": id_, "properties": props}

    for path in ("objects/contacts", "objects/companies", "owners"):
        respx.get(f"{BASE_URL}/crm/v3/{path}").respond(json={"results": []})
    stages = [{"id": "sent", "label": "Contract Sent"}, {"id": "won", "label": "Closed Won"}]
    respx.get(f"{BASE_URL}/crm/v3/pipelines/deals").respond(
        json={"results": [{"id": "default", "stages": stages}]}
    )
    old, fresh = "2026-10-01T00:00:00Z", "2026-12-10T00:00:00Z"
    respx.get(f"{BASE_URL}/crm/v3/objects/deals").mock(
        return_value=httpx.Response(
            200, json={"results": [raw("1", old), raw("2", fresh), raw("3", old, "won")]}
        )
    )
    routes = mock_activities(
        {"tasks": {"1": ["20"]}},
        {"tasks": {"20": {"hs_timestamp": "2026-12-21T12:00:00Z", "hs_task_status": "WAITING"}}},
    )

    result, _ = run_audit(client, 30, NOW)

    assert json.loads(routes["deals/tasks"].calls[0].request.content) == {"inputs": [{"id": "1"}]}
    [issue] = result.issues
    assert issue.details["next_action_at"] == NEXT_WEEK
    assert issue.details["priority"] == 3
