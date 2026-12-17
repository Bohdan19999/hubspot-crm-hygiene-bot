"""Export every issue from run_all_checks to CSV.

- UTF-8 with BOM, so Excel shows Cyrillic names correctly.
- One row per issue; a duplicate group becomes one row per contact, sharing a group_id.
- Only IDs, names and what is wrong: no email addresses or other contact details.
- Cells starting with = + - @ (or tab / carriage return) get a leading apostrophe, so
  spreadsheet apps treat them as text, not formulas (CSV/formula injection).
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

from crm_hygiene.checks import CheckResult, Issue
from crm_hygiene.models import Contact

COLUMNS = ["check", "severity", "record_type", "record_id", "name", "details",
           "hubspot_url", "group_id"]
DEAL_CHECKS = frozenset({"stale_deals"})
# HubSpot object type IDs: 0-1 = contacts, 0-3 = deals.
OBJECT_TYPE_IDS = {"contact": "0-1", "deal": "0-3"}
HUBSPOT_APP_URL = "https://app.hubspot.com"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_DETAILS = {
    "contacts_without_owner": "no owner",
    "contacts_missing_company": "no company",
    "contacts_missing_lifecycle_stage": "no lifecycle stage",
    "contacts_missing_email": "no email",
}
_REASONS = {"email": "same email", "name_company": "same name and company"}


def safe_cell(value: object) -> str:
    """Neutralise spreadsheet formulas: '=SUM(A1)' -> \"'=SUM(A1)\"."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def record_url(record_type: str, record_id: str, portal_id: str | None) -> str:
    if not portal_id:
        return ""
    return (f"{HUBSPOT_APP_URL}/contacts/{portal_id}/record/"
            f"{OBJECT_TYPE_IDS[record_type]}/{record_id}")


def _details(issue: Issue, stale_days: int, group_size: int = 0) -> str:
    if issue.check in _DETAILS:
        return _DETAILS[issue.check]
    if issue.check == "possible_duplicates":
        reasons = " and ".join(_REASONS.get(r, r) for r in issue.details.get("reasons", []))
        return f"possible duplicate ({reasons}); group of {group_size} contacts"
    if issue.check == "stale_deals":
        stage = issue.details.get("stage") or "unknown stage"
        days = issue.details.get("days", "?")
        return f"stage '{stage}' for {days} days (limit {stale_days})"
    return issue.message


def build_rows(
    result: CheckResult,
    portal_id: str | None = None,
    contacts: Iterable[Contact] = (),
) -> list[dict[str, str]]:
    """Rows for the CSV. `contacts` is only used to name the other members of a
    duplicate group (the Issue itself carries the first member's name)."""
    names = {c.id: " ".join(x.strip() for x in (c.first_name, c.last_name) if x and x.strip())
             for c in contacts}
    rows: list[dict[str, str]] = []
    group_no = 0
    for issue in result.issues:
        record_type = "deal" if issue.check in DEAL_CHECKS else "contact"
        base = {"check": issue.check, "severity": str(issue.severity),
                "record_type": record_type}
        if issue.check == "possible_duplicates":
            group_no += 1
            members = [(issue.record_id, issue.record_name)] + [
                (rid, names.get(rid, "")) for rid in issue.details.get("related_ids", [])
            ]
            details = _details(issue, result.stale_days, len(members))
            for rid, name in members:
                rows.append({**base, "record_id": rid, "name": name, "details": details,
                             "hubspot_url": record_url(record_type, rid, portal_id),
                             "group_id": f"dup-{group_no}"})
        else:
            rows.append({**base, "record_id": issue.record_id, "name": issue.record_name,
                         "details": _details(issue, result.stale_days),
                         "hubspot_url": record_url(record_type, issue.record_id, portal_id),
                         "group_id": ""})
    return rows


def write_issues_csv(
    result: CheckResult,
    path: str | Path,
    portal_id: str | None = None,
    contacts: Iterable[Contact] = (),
) -> int:
    """Write the CSV to `path` and return the number of data rows."""
    rows = build_rows(result, portal_id, contacts)
    with Path(path).open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    return len(rows)
