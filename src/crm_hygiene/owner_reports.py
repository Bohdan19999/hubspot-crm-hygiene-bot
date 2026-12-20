"""Personal reports: each owner gets the list of their own records to fix.

The shared report still lists everything. On top of it, every owner who has a Telegram
chat in the owner routes (see config.load_owner_routes) gets a message with only their
records. Owners without a route, records without an owner and records of deactivated
owners stay in the shared report only.

An issue belongs to Issue.owner_id: the contact's owner, the deal's owner, or for a
duplicate group the owner of its first contact.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date

from crm_hygiene.checks import CHECK_NAMES, CheckResult, Issue, Severity
from crm_hygiene.i18n import DEFAULT_LANG, Translator
from crm_hygiene.models import Owner
from crm_hygiene.report import (
    CHECK_SEVERITY,
    SEVERITY_EMOJI,
    SEVERITY_ORDER,
    _check_title,
    _example,
    _text,
)

EXAMPLES_PER_CHECK = 15  # an owner's own list can be longer than the shared one


@dataclass(frozen=True, slots=True)
class OwnerReport:
    owner_id: str
    owner_name: str
    chat_id: str
    result: CheckResult  # only this owner's issues


@dataclass(frozen=True, slots=True)
class OwnerSplit:
    reports: list[OwnerReport]
    unrouted_owner_ids: list[str]  # owners with issues but no chat: shared report only
    unknown_routes: list[str]  # route keys that match no active owner (typos, left the team)


def resolve_routes(
    routes: Mapping[str, str], owners: Iterable[Owner]
) -> tuple[dict[str, str], list[str]]:
    """Map route keys (owner ID or email) to owner IDs: ({owner_id: chat_id}, unknown keys).

    An ID route wins over an email route for the same owner.
    """
    owners = list(owners)
    by_email = {o.email.strip().lower(): o.id for o in owners if o.email}
    ids = {o.id for o in owners}
    by_owner: dict[str, str] = {}
    unknown = []
    for key, chat in sorted(routes.items(), key=lambda kv: kv[0].isdigit()):
        owner_id = key if key in ids else by_email.get(key)
        if owner_id is None:
            unknown.append(key)
        else:
            by_owner[owner_id] = chat
    return by_owner, sorted(unknown)


def _subset(result: CheckResult, issues: list[Issue]) -> CheckResult:
    counts = dict.fromkeys(CHECK_NAMES, 0)
    by_severity = dict.fromkeys((s.value for s in Severity), 0)
    for issue in issues:
        counts[issue.check] = counts.get(issue.check, 0) + 1
        by_severity[issue.severity.value] += 1
    return replace(result, issues=issues, counts=counts, by_severity=by_severity)


def split_by_owner(
    result: CheckResult,
    routes: Mapping[str, str],
    owners: Iterable[Owner],
) -> OwnerSplit:
    """One OwnerReport per routed owner who has at least one issue."""
    owners = list(owners)
    names = {o.id: o.name for o in owners}
    chats, unknown = resolve_routes(routes, owners)
    by_owner: dict[str, list[Issue]] = defaultdict(list)
    for issue in result.issues:
        if issue.owner_id:
            by_owner[issue.owner_id].append(issue)
    reports = [
        OwnerReport(
            owner_id,
            names.get(owner_id, f"id {owner_id}"),
            chats[owner_id],
            _subset(result, issues),
        )
        for owner_id, issues in by_owner.items()
        if owner_id in chats
    ]
    unrouted = sorted(o for o in by_owner if o not in chats)
    return OwnerSplit(reports, unrouted, unknown)


def build_owner_report(
    report: OwnerReport,
    today: date | None = None,
    lang: str = DEFAULT_LANG,
) -> str:
    """Telegram HTML with one owner's records. Send it through report.split_message."""
    t = Translator(lang)
    today = today or date.today()  # noqa: DTZ011 - report date in local time, like report.py
    result = report.result
    stale_days = result.stale_days
    sev = result.by_severity
    lines = [
        f"📋 <b>{t['owner_title'].format(date=f'{today:%d.%m.%Y}')}</b>",
        t["owner_intro"].format(
            name=_text(report.owner_name),
            records=f"<b>{t.count(result.total, 'records')}</b>",
        )
        + f" (🔴 {sev.get('high', 0)} · 🟠 {sev.get('medium', 0)} · 🟡 {sev.get('low', 0)})",
    ]
    checks = sorted(
        (c for c in result.counts if result.counts[c]),
        key=lambda c: SEVERITY_ORDER[CHECK_SEVERITY.get(c, Severity.LOW)],
    )
    for check in checks:
        count = result.counts[check]
        emoji = SEVERITY_EMOJI[CHECK_SEVERITY.get(check, Severity.LOW)]
        lines += ["", f"{emoji} <b>{_check_title(t, check, stale_days)}: {count}</b>"]
        examples = [i for i in result.issues if i.check == check][:EXAMPLES_PER_CHECK]
        lines += [_example(t, i) for i in examples]
        if count > len(examples):
            lines.append(t["and_more"].format(n=count - len(examples)))

    recs = t["recommendations"]
    todo = [recs[c] for c in checks if c in recs]
    lines += ["", f"💡 <b>{t['what_to_do']}</b>"]
    lines += [f"{n}. {text}" for n, text in enumerate(todo, 1)]
    lines += ["", f"<i>{t['owner_footer']}</i>"]
    return "\n".join(lines)


def delivery_note(sent: int, unrouted: int, lang: str = DEFAULT_LANG) -> str:
    """Line for the shared report: how many owners got their own list."""
    t = Translator(lang)
    note = "📬 " + t["owners_sent"].format(owners=t.count(sent, "owners"))
    if unrouted:
        note += " " + t["owners_unrouted"].format(n=unrouted)
    return note


def mask_chat(chat_id: str) -> str:
    """Hide most of a chat ID in logs: '-1001234567890' -> '***7890'."""
    return chat_id if chat_id.startswith("@") else "***" + chat_id[-4:]
