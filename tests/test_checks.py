from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from crm_hygiene.checks import (
    CHECK_NAMES,
    Severity,
    contacts_missing_company,
    contacts_missing_email,
    contacts_missing_lifecycle_stage,
    contacts_without_owner,
    possible_duplicates,
    run_all_checks,
    stale_deals,
)
from crm_hygiene.models import Contact, Deal

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def contact(
    id_, first="Olena", last="Test", email=None, company="Brightfield Labs", stage="lead", owner="1"
):
    return Contact(
        id=id_,
        first_name=first,
        last_name=last,
        email=email if email is not None else f"c{id_}@brightfieldlabs.com",
        company=company,
        lifecycle_stage=stage,
        owner_id=owner,
    )


def deal(id_, stage="Qualified To Buy", days_ago=5, name=None):
    entered = None if days_ago is None else NOW - timedelta(days=days_ago)
    return Deal(
        id=id_,
        name=name or f"Deal {id_}",
        amount=Decimal(1000),
        stage=stage,
        pipeline="Sales Pipeline",
        stage_entered_at=entered,
        owner_id="1",
    )


@pytest.fixture
def contacts():
    return [
        contact(
            "1", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com", "Kestrel Analytics"
        ),
        contact(
            "2", "Emma", "Halvorsen", "  Emma.Halvorsen@KESTRELANALYTICS.COM ", "Kestrel Analytics"
        ),
        contact("3", "Taras", "Moroz", owner=None),
        contact("4", "Iryna", "Bondar", company="  "),
        contact("5", "Dmytro", "Savchuk", stage=None),
        contact("6", "Anna", "Melnyk", email=""),
        contact("7", "Roman", "Lysenko"),
    ]


@pytest.fixture
def deals():
    return [
        deal("d1", "Qualified To Buy", days_ago=60, name="Kestrel Analytics – Pilot project"),
        deal("d2", "Contract Sent", days_ago=10),
        deal("d3", "Closed Won", days_ago=200),
        deal("d4", "Closed Lost", days_ago=90),
        deal("d5", "Appointment Scheduled", days_ago=None),
    ]


# ---- missing fields -------------------------------------------------------------


def test_contacts_without_owner(contacts):
    issues = contacts_without_owner(contacts)
    assert [i.record_id for i in issues] == ["3"]
    assert issues[0].check == "contacts_without_owner"
    assert issues[0].severity is Severity.MEDIUM
    assert "Taras Moroz" in issues[0].message


def test_contacts_missing_company_treats_whitespace_as_empty(contacts):
    assert [i.record_id for i in contacts_missing_company(contacts)] == ["4"]


def test_contacts_missing_lifecycle_stage(contacts):
    assert [i.record_id for i in contacts_missing_lifecycle_stage(contacts)] == ["5"]


def test_contacts_missing_email(contacts):
    issues = contacts_missing_email(contacts)
    assert [i.record_id for i in issues] == ["6"]
    assert issues[0].severity is Severity.HIGH


# ---- duplicates -----------------------------------------------------------------


def test_duplicates_same_email_different_case_and_spaces(contacts):
    [issue] = possible_duplicates(contacts)
    assert issue.check == "possible_duplicates"
    assert issue.record_id == "1"
    assert "[2]" in issue.message
    assert "Emma Halvorsen" in issue.message
    assert "@" not in issue.message  # never leak emails into messages


def test_duplicates_same_name_and_company_with_different_emails():
    people = [
        contact("1", "Emma", "Halvorsen", "emma@kestrelanalytics.com", "Kestrel Analytics"),
        contact("2", " EMMA ", "halvorsen", "e.halvorsen@gmail.com", "kestrel  analytics"),
    ]
    [issue] = possible_duplicates(people)
    assert "same name and company" in issue.message


def test_same_name_without_company_is_not_a_duplicate():
    people = [
        contact("1", "Emma", "Halvorsen", company=None),
        contact("2", "Emma", "Halvorsen", company=None),
    ]
    assert possible_duplicates(people) == []


def test_overlapping_matches_form_one_group():
    people = [
        contact("1", "Emma", "Halvorsen", "emma@kestrelanalytics.com", "Kestrel Analytics"),
        contact("2", "Emma", "Halvorsen", "other@kestrelanalytics.com", "Kestrel Analytics"),
        contact("3", "E.", "H.", "OTHER@kestrelanalytics.com", "Nordwave Systems"),
    ]
    [issue] = possible_duplicates(people)
    assert "2 other contact(s) [2, 3]" in issue.message
    assert "same email and same name and company" in issue.message


# ---- stale deals ----------------------------------------------------------------


def test_stale_deals_flags_open_deal_60_days_in_stage(deals):
    [issue] = stale_deals(deals, stale_days=30, now=NOW)
    assert issue.record_id == "d1"
    assert issue.severity is Severity.HIGH
    assert "60 days" in issue.message and "Qualified To Buy" in issue.message


def test_stale_deals_skips_closed_and_undated(deals):
    ids = {i.record_id for i in stale_deals(deals, stale_days=0, now=NOW)}
    assert ids == {"d1", "d2"}


def test_stale_deals_boundary_is_strictly_more_than_n_days():
    exactly_30 = [deal("x", days_ago=30)]
    assert stale_deals(exactly_30, stale_days=30, now=NOW) == []
    just_over = [replace(exactly_30[0], stage_entered_at=NOW - timedelta(days=30, seconds=1))]
    assert len(stale_deals(just_over, stale_days=30, now=NOW)) == 1


def test_stale_deals_rejects_negative_days(deals):
    with pytest.raises(ValueError):
        stale_deals(deals, stale_days=-1, now=NOW)


# ---- run_all_checks -------------------------------------------------------------


def test_run_all_checks_summary(contacts, deals):
    result = run_all_checks(contacts, deals, stale_days=30, now=NOW)

    assert result.counts == {
        "contacts_without_owner": 1,
        "deactivated_owner": 0,
        "contacts_missing_company": 1,
        "contacts_missing_lifecycle_stage": 1,
        "contacts_missing_email": 1,
        "possible_duplicates": 1,
        "stale_deals": 1,
    }
    assert list(result.counts) == list(CHECK_NAMES)
    assert result.total == 6
    assert result.by_severity == {"high": 3, "medium": 2, "low": 1}
    assert (result.contacts_checked, result.deals_checked) == (7, 5)
    assert result.deals_without_stage_date == 1


def test_checks_do_not_modify_input(contacts, deals):
    before = (list(contacts), list(deals))
    run_all_checks(contacts, deals, stale_days=0, now=NOW)
    assert (contacts, deals) == before


# ---- proof cases: duplicates and stale deals on synthetic data -------------------


def test_duplicate_pair_by_email_only_case_and_spaces():
    # Different name and no company on the second record, so only the email rule can match.
    pair = [
        contact(
            "101", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com", "Kestrel Analytics"
        ),
        contact("102", "E.", "Halvorsen", "  EMMA.Halvorsen@KestrelAnalytics.COM\t", company=None),
    ]
    [issue] = possible_duplicates(pair)
    assert issue.record_id == "101"
    assert issue.details == {"related_ids": ["102"], "reasons": ["email"]}


def test_duplicate_pair_by_name_and_company_with_different_emails():
    pair = [
        contact("201", "Taras", "Moroz", "taras.moroz@nordwavesystems.com", "Nordwave Systems"),
        contact("202", "taras ", " MOROZ", "t.moroz.private@gmail.com", "Nordwave  Systems"),
    ]
    [issue] = possible_duplicates(pair)
    assert issue.record_id == "201"
    assert issue.details == {"related_ids": ["202"], "reasons": ["name_company"]}


def test_stale_deals_45_days_flagged_30_and_10_not():
    deals = [
        deal("s45", "Presentation Scheduled", days_ago=45, name="Stuck 45 days"),
        deal("s30", "Presentation Scheduled", days_ago=30, name="Exactly 30 days"),
        deal("s10", "Presentation Scheduled", days_ago=10, name="Fresh 10 days"),
    ]
    [issue] = stale_deals(deals, stale_days=30, now=NOW)
    assert issue.record_id == "s45"
    assert issue.details == {"stage": "Presentation Scheduled", "days": 45}


def test_proof_cases_end_to_end_through_run_all_checks():
    contacts = [
        contact(
            "101", "Emma", "Halvorsen", "emma.halvorsen@kestrelanalytics.com", "Kestrel Analytics"
        ),
        contact("102", "E.", "Halvorsen", " Emma.Halvorsen@KESTRELANALYTICS.com ", None),
        contact("201", "Taras", "Moroz", "taras.moroz@nordwavesystems.com", "Nordwave Systems"),
        contact("202", "Taras", "Moroz", "t.moroz.private@gmail.com", "Nordwave Systems"),
        contact("301", "Iryna", "Bondar", "iryna.bondar@oaklineretail.com", "Oakline Retail"),
    ]
    deals = [
        deal("s45", days_ago=45),
        deal("s30", days_ago=30),
        deal("s10", days_ago=10),
    ]
    result = run_all_checks(contacts, deals, stale_days=30, now=NOW)

    assert result.counts["possible_duplicates"] == 2
    assert result.counts["stale_deals"] == 1
    dup_ids = {i.record_id for i in result.issues if i.check == "possible_duplicates"}
    assert dup_ids == {"101", "201"}
