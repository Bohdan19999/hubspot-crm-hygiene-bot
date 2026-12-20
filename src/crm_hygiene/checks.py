"""CRM hygiene checks.

Pure functions over the CRM-agnostic models: no I/O, no CRM-specific code, and they
never modify their input. Each check returns a list of Issue.

Messages never contain email addresses, so they are safe to print or send as is.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from crm_hygiene.models import Contact, Deal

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


@dataclass(frozen=True, slots=True)
class CheckResult:
    issues: list[Issue]
    counts: dict[str, int]  # issues per check, every check present (0 included)
    contacts_checked: int
    deals_checked: int
    stale_days: int
    deals_without_stage_date: int = 0
    by_severity: dict[str, int] = field(default_factory=dict)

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
        Issue(check, severity, c.id, f"{_label(c)} has no {what}", record_name=_name(c))
        for c in contacts
        if _blank(get(c))
    ]


# ---- checks -------------------------------------------------------------------


def contacts_without_owner(contacts: Iterable[Contact]) -> list[Issue]:
    return _missing_field(
        contacts, "contacts_without_owner", Severity.MEDIUM, lambda c: c.owner_id, "owner"
    )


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


def possible_duplicates(contacts: Sequence[Contact]) -> list[Issue]:
    """One issue per group of contacts that look like the same person.

    Two contacts match when their normalized email is equal, or when first name,
    last name and company are all present and equal after normalization. Matches
    chain: if A~B by email and B~C by name, A, B and C form one group.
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
        issues.append(
            Issue(
                "possible_duplicates",
                Severity.HIGH,
                first.id,
                f"{_label(first)} may be a duplicate of {len(others)} other contact(s) "
                f"[{others_txt}]: {why}",
                record_name=_name(first),
                details={
                    "related_ids": [o.id for o in others],
                    "reasons": sorted(
                        "email" if r == "same email" else "name_company"
                        for r in group_reasons[root]
                    ),
                },
            )
        )
    return issues


def stale_deals(
    deals: Iterable[Deal],
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> list[Issue]:
    """Open deals whose current stage was entered more than `stale_days` days ago.

    Deals in Closed Won / Closed Lost are skipped, and so are deals with no stage
    entry date (they can't be judged; run_all_checks reports how many there were).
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
            issues.append(
                Issue(
                    "stale_deals",
                    Severity.HIGH,
                    d.id,
                    f"Deal '{name or d.id}' has been in stage "
                    f"'{d.stage or 'unknown'}' for {days} day{'s' if days != 1 else ''} "
                    f"(limit {stale_days})",
                    record_name=name,
                    details={"stage": d.stage, "days": days},
                )
            )
    return issues


CHECK_NAMES = (
    "contacts_without_owner",
    "contacts_missing_company",
    "contacts_missing_lifecycle_stage",
    "contacts_missing_email",
    "possible_duplicates",
    "stale_deals",
)


def run_all_checks(
    contacts: Sequence[Contact],
    deals: Sequence[Deal],
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> CheckResult:
    issues = [
        *contacts_without_owner(contacts),
        *contacts_missing_company(contacts),
        *contacts_missing_lifecycle_stage(contacts),
        *contacts_missing_email(contacts),
        *possible_duplicates(contacts),
        *stale_deals(deals, stale_days, now),
    ]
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
    )
