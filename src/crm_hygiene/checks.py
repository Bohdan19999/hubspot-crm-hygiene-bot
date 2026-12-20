"""CRM hygiene checks.

Pure functions over the CRM-agnostic models: no I/O, no CRM-specific code, and they
never modify their input. Each check returns a list of Issue.

Messages never contain email addresses, so they are safe to print or send as is.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from crm_hygiene.models import Activity, Company, Contact, ContactHistory, Deal, Owner

DEFAULT_STALE_DAYS = 30
CLOSED_STAGES = frozenset({"closed won", "closed lost"})


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True, slots=True)
class Issue:
    check: str
    severity: Severity
    record_id: str
    message: str
    # Structured extras for reports, so they never have to parse `message`.
    record_name: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    record_type: str = "contact"  # contact | company | deal
    # Active owner who should fix it; None when nobody can (no owner, deactivated owner).
    owner_id: str | None = None


@dataclass(frozen=True, slots=True)
class CheckResult:
    issues: list[Issue]
    counts: dict[str, int]  # issues per check, every check present (0 included)
    contacts_checked: int
    deals_checked: int
    stale_days: int
    deals_without_stage_date: int = 0
    by_severity: dict[str, int] = field(default_factory=dict)
    companies_checked: int = 0

    @property
    def total(self) -> int:
        return len(self.issues)


# ---- helpers ------------------------------------------------------------------


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _norm(value: str | None) -> str:
    """Case- and whitespace-insensitive form: '  Emma  HALVORSEN ' -> 'emma halvorsen'."""
    return " ".join((value or "").split()).casefold()


def _name(c: Contact) -> str:
    return " ".join(x.strip() for x in (c.first_name, c.last_name) if not _blank(x))


def _label(c: Contact) -> str:
    name = _name(c)
    return f"{name} (id {c.id})" if name else f"contact {c.id}"


def _missing_field(
    contacts: Iterable[Contact],
    check: str,
    severity: Severity,
    get: Callable[[Contact], str | None],
    what: str,
) -> list[Issue]:
    return [
        Issue(
            check,
            severity,
            c.id,
            f"{_label(c)} has no {what}",
            record_name=_name(c),
            owner_id=None if _blank(c.owner_id) else c.owner_id,
        )
        for c in contacts
        if _blank(get(c))
    ]


# ---- checks -------------------------------------------------------------------


def contacts_without_owner(contacts: Iterable[Contact]) -> list[Issue]:
    return _missing_field(
        contacts, "contacts_without_owner", Severity.MEDIUM, lambda c: c.owner_id, "owner"
    )


def deactivated_owner(
    contacts: Iterable[Contact],
    companies: Iterable[Company],
    deals: Iterable[Deal],
    owners: Iterable[Owner],
) -> list[Issue]:
    """Records assigned to someone in `owners`, the list of deactivated owners.

    They look owned but nobody works on them. Closed deals are included.
    """
    # An owner without a name is called by their email: show the ID instead.
    names = {o.id: f"id {o.id}" if "@" in o.name else o.name for o in owners}
    records = [
        *(("deal", d.id, (d.name or "").strip(), d.owner_id) for d in deals),
        *(("company", c.id, (c.name or "").strip(), c.owner_id) for c in companies),
        *(("contact", c.id, _name(c), c.owner_id) for c in contacts),
    ]
    return [
        Issue(
            "deactivated_owner",
            Severity.MEDIUM,
            id_,
            f"{type_.capitalize()} '{name or id_}' belongs to deactivated owner {names[owner_id]}",
            record_name=name,
            details={"owner": names[owner_id]},
            record_type=type_,
        )
        for type_, id_, name, owner_id in records
        if owner_id in names
    ]


def contacts_missing_company(contacts: Iterable[Contact]) -> list[Issue]:
    return _missing_field(
        contacts, "contacts_missing_company", Severity.LOW, lambda c: c.company, "company"
    )


def contacts_missing_lifecycle_stage(contacts: Iterable[Contact]) -> list[Issue]:
    return _missing_field(
        contacts,
        "contacts_missing_lifecycle_stage",
        Severity.MEDIUM,
        lambda c: c.lifecycle_stage,
        "lifecycle stage",
    )


def contacts_missing_email(contacts: Iterable[Contact]) -> list[Issue]:
    return _missing_field(
        contacts, "contacts_missing_email", Severity.HIGH, lambda c: c.email, "email"
    )


def _history_rank(h: ContactHistory) -> tuple[int, int, datetime]:
    never = datetime.min.replace(tzinfo=UTC)
    return (h.deals, h.notes + h.meetings + h.tasks, h.last_activity_at or never)


def _main_record(histories: Mapping[str, ContactHistory]) -> str | None:
    """ID of the record with the most history, or None when there is no clear winner.

    Deals count first, then notes + meetings + tasks, then the latest activity.
    """
    ranked = sorted(histories, key=lambda i: _history_rank(histories[i]), reverse=True)
    best, second = ranked[0], ranked[1]
    if _history_rank(histories[best]) == _history_rank(histories[second]):
        return None
    return best


def possible_duplicates(
    contacts: Sequence[Contact],
    histories: Mapping[str, ContactHistory] | None = None,
) -> list[Issue]:
    """One issue per group of contacts that look like the same person.

    Two contacts match when their normalized email is equal, or when first name,
    last name and company are all present and equal after normalization. Matches
    chain: if A~B by email and B~C by name, A, B and C form one group.

    With `histories` (by contact ID), each issue also says what history every member
    has and which one looks like the main record.
    """
    parent = list(range(len(contacts)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    reasons: dict[int, set[str]] = defaultdict(set)  # keyed by any member index
    keys: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for i, c in enumerate(contacts):
        if not _blank(c.email):
            keys[("email", _norm(c.email))].append(i)
        name_key = (_norm(c.first_name), _norm(c.last_name), _norm(c.company))
        if all(name_key):
            keys[("name", *name_key)].append(i)

    for key, members in keys.items():
        if len(members) < 2:
            continue
        for m in members[1:]:
            parent[find(m)] = find(members[0])
        reasons[members[0]].add("same email" if key[0] == "email" else "same name and company")

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(contacts)):
        groups[find(i)].append(i)
    group_reasons: dict[int, set[str]] = defaultdict(set)
    for i, rs in reasons.items():
        group_reasons[find(i)] |= rs

    issues = []
    for root, members in groups.items():
        if len(members) < 2:
            continue
        first, *others = (contacts[i] for i in members)
        why = " and ".join(sorted(group_reasons[root]))
        others_txt = ", ".join(o.id for o in others)
        details: dict[str, Any] = {
            "related_ids": [o.id for o in others],
            "reasons": sorted(
                "email" if r == "same email" else "name_company" for r in group_reasons[root]
            ),
        }
        if histories is not None:
            group = {c.id: histories.get(c.id, ContactHistory()) for c in (first, *others)}
            details |= {"histories": group, "main_id": _main_record(group)}
        issues.append(
            Issue(
                "possible_duplicates",
                Severity.HIGH,
                first.id,
                f"{_label(first)} may be a duplicate of {len(others)} other contact(s) "
                f"[{others_txt}]: {why}",
                record_name=_name(first),
                details=details,
                owner_id=None if _blank(first.owner_id) else first.owner_id,
            )
        )
    return issues


def next_action_at(activities: Iterable[Activity], now: datetime) -> datetime | None:
    """When the nearest open meeting or task in the future is, or None."""
    return min((a.at for a in activities if a.is_open and a.at and a.at > now), default=None)


def _deal_priority(has_owner: bool, has_next_action: bool) -> int:
    """1 = no owner and no next action, 2 = no next action, 3 = a next action is planned."""
    if has_next_action:
        return 3
    return 2 if has_owner else 1


def stale_deals(
    deals: Iterable[Deal],
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
    activities: Mapping[str, Sequence[Activity]] | None = None,
    deactivated_owner_ids: Collection[str] = (),
) -> list[Issue]:
    """Open deals whose current stage was entered more than `stale_days` days ago.

    Deals in Closed Won / Closed Lost are skipped, and so are deals with no stage
    entry date (they can't be judged; run_all_checks reports how many there were).

    With `activities` (by deal ID), each issue also gets its next action and a priority,
    and the most urgent deals come first. A deactivated owner counts as no owner.
    """
    if stale_days < 0:
        raise ValueError("stale_days must be >= 0")
    now = now or datetime.now(UTC)
    limit = timedelta(days=stale_days)
    issues = []
    for d in deals:
        if _norm(d.stage) in CLOSED_STAGES or d.stage_entered_at is None:
            continue
        age = now - d.stage_entered_at
        if age > limit:
            days = age.days
            name = (d.name or "").strip()
            details: dict[str, Any] = {"stage": d.stage, "days": days}
            if activities is not None:
                has_owner = not _blank(d.owner_id) and d.owner_id not in deactivated_owner_ids
                next_at = next_action_at(activities.get(d.id, ()), now)
                details |= {
                    "has_owner": has_owner,
                    "next_action_at": next_at,
                    "priority": _deal_priority(has_owner, next_at is not None),
                }
            issues.append(
                Issue(
                    "stale_deals",
                    Severity.HIGH,
                    d.id,
                    f"Deal '{name or d.id}' has been in stage "
                    f"'{d.stage or 'unknown'}' for {days} day{'s' if days != 1 else ''} "
                    f"(limit {stale_days})",
                    record_name=name,
                    details=details,
                    record_type="deal",
                    owner_id=(
                        None
                        if _blank(d.owner_id) or d.owner_id in deactivated_owner_ids
                        else d.owner_id
                    ),
                )
            )
    if activities is not None:
        issues.sort(key=lambda i: (i.details["priority"], -i.details["days"]))
    return issues


# Report and CSV order: duplicates always come first.
CHECK_NAMES = (
    "possible_duplicates",
    "contacts_without_owner",
    "deactivated_owner",
    "contacts_missing_company",
    "contacts_missing_lifecycle_stage",
    "contacts_missing_email",
    "stale_deals",
)


def run_all_checks(
    contacts: Sequence[Contact],
    deals: Sequence[Deal],
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
    *,
    histories: Mapping[str, ContactHistory] | None = None,
    companies: Sequence[Company] = (),
    deactivated_owners: Sequence[Owner] = (),
    activities: Mapping[str, Sequence[Activity]] | None = None,
) -> CheckResult:
    gone = {o.id for o in deactivated_owners}
    issues = [
        *possible_duplicates(contacts, histories),
        *contacts_without_owner(contacts),
        *deactivated_owner(contacts, companies, deals, deactivated_owners),
        *contacts_missing_company(contacts),
        *contacts_missing_lifecycle_stage(contacts),
        *contacts_missing_email(contacts),
        *stale_deals(deals, stale_days, now, activities, gone),
    ]
    # A deactivated owner can't fix anything: those issues belong to nobody.
    issues = [replace(i, owner_id=None) if i.owner_id in gone else i for i in issues]
    counts = dict.fromkeys(CHECK_NAMES, 0)
    by_severity = dict.fromkeys((s.value for s in Severity), 0)
    for issue in issues:
        counts[issue.check] += 1
        by_severity[issue.severity.value] += 1
    no_date = sum(
        1 for d in deals if d.stage_entered_at is None and _norm(d.stage) not in CLOSED_STAGES
    )
    return CheckResult(
        issues=issues,
        counts=counts,
        contacts_checked=len(contacts),
        deals_checked=len(deals),
        stale_days=stale_days,
        deals_without_stage_date=no_date,
        by_severity=by_severity,
        companies_checked=len(companies),
    )
