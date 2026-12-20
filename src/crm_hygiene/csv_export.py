"""Export every issue from run_all_checks to CSV.

- UTF-8 with BOM, so Excel shows Cyrillic names correctly.
- One row per issue; a duplicate group becomes one row per contact, sharing a group_id.
- Only IDs, names and what is wrong: no email addresses or other contact details.
- Cells starting with = + - @ (or tab / carriage return) get a leading apostrophe, so
  spreadsheet apps treat them as text, not formulas (CSV/formula injection).
- The `details` column uses the report language (texts in crm_hygiene.i18n); column
  names and check IDs stay in English so the file is easy to filter and process.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

from crm_hygiene.checks import CheckResult, Issue
from crm_hygiene.i18n import DEFAULT_LANG, Translator
from crm_hygiene.models import Contact

COLUMNS = [
    "check",
    "severity",
    "record_type",
    "record_id",
    "name",
    "details",
    "hubspot_url",
    "group_id",
    "has_next_action",
    "next_action_date",
    "priority",
]
# HubSpot object type IDs.
OBJECT_TYPE_IDS = {"contact": "0-1", "company": "0-2", "deal": "0-3"}
HUBSPOT_APP_URL = "https://app.hubspot.com"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: object) -> str:
    """Neutralise spreadsheet formulas: '=SUM(A1)' -> \"'=SUM(A1)\"."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def record_url(record_type: str, record_id: str, portal_id: str | None) -> str:
    if not portal_id:
        return ""
    return (
        f"{HUBSPOT_APP_URL}/contacts/{portal_id}/record/{OBJECT_TYPE_IDS[record_type]}/{record_id}"
    )


def _details(t: Translator, issue: Issue, stale_days: int, group_size: int = 0) -> str:
    simple = t["csv_details"]
    if issue.check in simple:
        return simple[issue.check]
    if issue.check == "possible_duplicates":
        why = t["duplicate_reasons"]
        reasons = t["reasons_joiner"].join(why.get(r, r) for r in issue.details.get("reasons", []))
        return t["csv_duplicate"].format(reasons=reasons, size=group_size)
    if issue.check == "deactivated_owner":
        return t["csv_deactivated_owner"].format(owner=issue.details["owner"])
    if issue.check == "stale_deals":
        stage = issue.details.get("stage") or t["unknown_stage"]
        days = int(issue.details.get("days", 0))
        return t["csv_stale"].format(stage=stage, days=t.count(days, "days"), limit=stale_days)
    return issue.message


def _priority_columns(issue: Issue) -> dict[str, str]:
    """has_next_action, next_action_date and priority; empty where they don't apply."""
    columns = {"has_next_action": "", "next_action_date": "", "priority": ""}
    if issue.check == "possible_duplicates":
        columns["priority"] = "1"
    elif "priority" in issue.details:
        next_at = issue.details["next_action_at"]
        columns = {
            "has_next_action": "yes" if next_at else "no",
            "next_action_date": f"{next_at:%Y-%m-%d}" if next_at else "",
            "priority": str(issue.details["priority"]),
        }
    return columns


def build_rows(
    result: CheckResult,
    portal_id: str | None = None,
    contacts: Iterable[Contact] = (),
    lang: str = DEFAULT_LANG,
) -> list[dict[str, str]]:
    """Rows for the CSV. `contacts` is only used to name the other members of a
    duplicate group (the Issue itself carries the first member's name)."""
    t = Translator(lang)
    names = {
        c.id: " ".join(x.strip() for x in (c.first_name, c.last_name) if x and x.strip())
        for c in contacts
    }
    rows: list[dict[str, str]] = []
    group_no = 0
    for issue in result.issues:
        record_type = issue.record_type
        base = {
            "check": issue.check,
            "severity": str(issue.severity),
            "record_type": record_type,
            **_priority_columns(issue),
        }
        if issue.check == "possible_duplicates":
            group_no += 1
            members = [(issue.record_id, issue.record_name)] + [
                (rid, names.get(rid, "")) for rid in issue.details.get("related_ids", [])
            ]
            details = _details(t, issue, result.stale_days, len(members))
            histories = issue.details.get("histories", {})
            main_id = issue.details.get("main_id")
            for rid, name in members:
                extra = f"; {t.history(histories[rid])}" if rid in histories else ""
                if rid == main_id:
                    extra += f"; {t['main_record']}"
                rows.append(
                    {
                        **base,
                        "record_id": rid,
                        "name": name,
                        "details": details + extra,
                        "hubspot_url": record_url(record_type, rid, portal_id),
                        "group_id": f"dup-{group_no}",
                    }
                )
        else:
            rows.append(
                {
                    **base,
                    "record_id": issue.record_id,
                    "name": issue.record_name,
                    "details": _details(t, issue, result.stale_days),
                    "hubspot_url": record_url(record_type, issue.record_id, portal_id),
                    "group_id": "",
                }
            )
    return rows


def write_issues_csv(
    result: CheckResult,
    path: str | Path,
    portal_id: str | None = None,
    contacts: Iterable[Contact] = (),
    lang: str = DEFAULT_LANG,
) -> int:
    """Write the CSV to `path` and return the number of data rows."""
    rows = build_rows(result, portal_id, contacts, lang)
    with Path(path).open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    return len(rows)
