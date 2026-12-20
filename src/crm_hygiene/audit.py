"""Fetch everything the checks need and run them.

Extra details (such as the history of duplicate contacts) are only fetched for the records
that need them, so the number of API calls stays small.
"""

from __future__ import annotations

from datetime import UTC, datetime

from crm_hygiene.checks import (
    DEFAULT_STALE_DAYS,
    CheckResult,
    possible_duplicates,
    run_all_checks,
)
from crm_hygiene.connectors.hubspot_client import HubSpotClient
from crm_hygiene.models import Contact


def run_audit(
    client: HubSpotClient,
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> tuple[CheckResult, list[Contact]]:
    """Return the check results and the contacts they were computed from."""
    now = now or datetime.now(UTC)
    contacts = client.get_contacts()
    companies = client.get_companies()
    deals = client.get_deals()
    deactivated_owners = client.get_deactivated_owners()

    duplicate_ids = {
        record_id
        for issue in possible_duplicates(contacts)
        for record_id in (issue.record_id, *issue.details["related_ids"])
    }
    histories = client.get_contact_histories([c for c in contacts if c.id in duplicate_ids])

    result = run_all_checks(
        contacts,
        deals,
        stale_days,
        now,
        histories=histories,
        companies=companies,
        deactivated_owners=deactivated_owners,
    )
    return result, contacts
