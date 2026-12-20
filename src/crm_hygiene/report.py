"""Turn check results into a Telegram-ready report (Ukrainian or English).

The report is Telegram HTML (parse_mode=HTML): every value from the CRM is escaped.
It contains only names and record IDs, never email addresses. Layout and logic live
here once; all words come from crm_hygiene.i18n.
"""

from __future__ import annotations

from datetime import date
from html import escape

from crm_hygiene.checks import CheckResult, Issue, Severity
from crm_hygiene.i18n import DEFAULT_LANG, Translator

MAX_LENGTH = 4000  # Telegram's hard limit is 4096; keep a margin
EXAMPLES_PER_CHECK = 3
MAX_GROUP_MEMBERS = 5  # records listed per duplicate group; the CSV has them all
MAX_TEXT = 100  # longest name or stage shown in the report

SEVERITY_EMOJI = {Severity.HIGH: "🔴", Severity.MEDIUM: "🟠", Severity.LOW: "🟡"}
SEVERITY_ORDER = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}

CHECK_SEVERITY = {
    "contacts_without_owner": Severity.MEDIUM,
    "deactivated_owner": Severity.MEDIUM,
    "contacts_missing_company": Severity.LOW,
    "contacts_missing_lifecycle_stage": Severity.MEDIUM,
    "contacts_missing_email": Severity.HIGH,
    "possible_duplicates": Severity.HIGH,
    "stale_deals": Severity.HIGH,
}


def _text(value: str) -> str:
    """One-line, length-limited, HTML-escaped CRM text."""
    value = " ".join(value.split())
    if len(value) > MAX_TEXT:
        value = value[: MAX_TEXT - 1] + "…"
    return escape(value)


def _check_title(t: Translator, check: str, stale_days: int) -> str:
    title = t["check_titles"].get(check, check)
    return title.format(days=t.count(stale_days, "days"))


def _example(t: Translator, issue: Issue) -> str:
    name = _text(issue.record_name) if issue.record_name else t["unnamed"]
    line = f"• {name} (id {escape(issue.record_id)})"
    if issue.check == "possible_duplicates":
        related_ids = issue.details.get("related_ids", [])
        related = ", ".join(escape(i) for i in related_ids[:MAX_GROUP_MEMBERS])
        if len(related_ids) > MAX_GROUP_MEMBERS:
            related += " " + t["and_more"].format(n=len(related_ids) - MAX_GROUP_MEMBERS)
        why = t["duplicate_reasons"]
        reasons = t["reasons_joiner"].join(
            why[r] for r in issue.details.get("reasons", []) if r in why
        )
        line += ": " + t["duplicate_of"].format(ids=related)
        if reasons:
            line += f" ({reasons})"
        line += _group_history(t, issue)
    elif issue.check == "deactivated_owner":
        line += ": " + t["deactivated_owner"].format(
            type=t["record_types"][issue.record_type], owner=_text(issue.details["owner"])
        )
    elif issue.check == "stale_deals":
        days = int(issue.details.get("days", 0))
        stage = _text(str(issue.details.get("stage") or t["unknown_stage"]))
        line += f": {t['stage_quote'].format(stage=stage)}, {t.count(days, 'days')}"
        line += _deal_urgency(t, issue)
    return line


def _deal_urgency(t: Translator, issue: Issue) -> str:
    """', no active owner, no next action' or ', next action 21.12.2026'."""
    if "priority" not in issue.details:
        return ""
    next_at = issue.details["next_action_at"]
    notes = [] if issue.details["has_owner"] else [t["no_active_owner"]]
    notes.append(
        t["next_action"].format(date=f"{next_at:%d.%m.%Y}") if next_at else t["no_next_action"]
    )
    return ", " + ", ".join(notes)


def _group_history(t: Translator, issue: Issue) -> str:
    """One extra line per duplicate record: what history it has; the main record first."""
    main_id = issue.details.get("main_id")
    histories = sorted(issue.details.get("histories", {}).items(), key=lambda x: x[0] != main_id)
    text = ""
    for record_id, history in histories[:MAX_GROUP_MEMBERS]:
        mark = f" ⭐ {t['main_record']}" if record_id == main_id else ""
        text += f"\n   ◦ id {escape(record_id)}: {t.history(history)}{mark}"
    if len(histories) > MAX_GROUP_MEMBERS:
        text += "\n   " + t["and_more"].format(n=len(histories) - MAX_GROUP_MEMBERS)
    return text


def mask_email(email: str | None) -> str:
    """Hide the local part of an address: 'anna@x.com' -> 'a***@x.com'."""
    if not email or not email.strip():
        return "—"
    local, sep, domain = email.strip().partition("@")
    if not sep:
        return local[:1] + "***"
    return f"{local[:1]}***@{domain}"


def build_report(
    result: CheckResult,
    stale_days: int,
    today: date | None = None,
    lang: str = DEFAULT_LANG,
) -> str:
    """Build the Telegram report text (HTML). Send it through split_message."""
    t = Translator(lang)
    today = today or date.today()
    header = [
        f"🧹 <b>{t['title'].format(date=f'{today:%d.%m.%Y}')}</b>",
        t["checked_with_companies" if result.companies_checked else "checked"].format(
            companies=t.count(result.companies_checked, "companies"),
            contacts=t.count(result.contacts_checked, "contacts"),
            deals=t.count(result.deals_checked, "deals"),
        ),
    ]
    no_date_note = []
    if result.deals_without_stage_date:
        n = result.deals_without_stage_date
        no_date_note = ["ℹ️ " + t["no_stage_date"].format(count=t.count(n, "open_deals"), n=n)]

    if result.total == 0:
        lines = [
            *header,
            "",
            f"✅ <b>{t['no_issues']}</b> {t['no_issues_tail']}",
            *([""] + no_date_note if no_date_note else []),
        ]
        return "\n".join(lines)

    sev = result.by_severity
    lines = [
        *header,
        (
            f"{t['issues_found']}: <b>{result.total}</b> "
            f"(🔴 {sev.get('high', 0)} · 🟠 {sev.get('medium', 0)} · 🟡 {sev.get('low', 0)})"
        ),
    ]

    checks = sorted(
        result.counts, key=lambda c: SEVERITY_ORDER[CHECK_SEVERITY.get(c, Severity.LOW)]
    )
    for check in (c for c in checks if result.counts[c]):
        count = result.counts[check]
        emoji = SEVERITY_EMOJI[CHECK_SEVERITY.get(check, Severity.LOW)]
        lines += ["", f"{emoji} <b>{_check_title(t, check, stale_days)}: {count}</b>"]
        examples = [i for i in result.issues if i.check == check][:EXAMPLES_PER_CHECK]
        lines += [_example(t, i) for i in examples]
        if count > len(examples):
            lines.append(t["and_more"].format(n=count - len(examples)))

    clean = [_check_title(t, c, stale_days) for c in checks if not result.counts[c]]
    if clean:
        clean_list = ", ".join(title[:1].lower() + title[1:] for title in clean)
        lines += ["", f"✅ {t['no_problems_in']}: {clean_list}."]

    if no_date_note:
        lines += ["", *no_date_note]

    recs = t["recommendations"]
    todo = [recs[c] for c in checks if result.counts[c] and c in recs]
    lines += ["", f"💡 <b>{t['what_to_do']}</b>"]
    lines += [f"{n}. {text}" for n, text in enumerate(todo, 1)]
    lines += ["", f"<i>{t['read_only']}</i>"]
    return "\n".join(lines)


def split_message(text: str, limit: int = MAX_LENGTH) -> list[str]:
    """Split a report into messages of at most `limit` characters.

    Splits between sections (blank lines) where possible, otherwise between lines. A line
    is never cut, so every HTML tag stays closed; build_report keeps single lines short.
    """
    parts: list[str] = []
    current = ""
    for section in text.split("\n\n"):
        candidate = f"{current}\n\n{section}" if current else section
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
            current = ""
        for line in section.split("\n"):
            candidate = f"{current}\n{line}" if current else line
            if current and len(candidate) > limit:
                parts.append(current)
                candidate = line
            current = candidate
    if current:
        parts.append(current)
    return parts
