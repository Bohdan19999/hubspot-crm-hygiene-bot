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

SEVERITY_EMOJI = {Severity.HIGH: "🔴", Severity.MEDIUM: "🟠", Severity.LOW: "🟡"}
SEVERITY_ORDER = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}

CHECK_SEVERITY = {
    "contacts_without_owner": Severity.MEDIUM,
    "contacts_missing_company": Severity.LOW,
    "contacts_missing_lifecycle_stage": Severity.MEDIUM,
    "contacts_missing_email": Severity.HIGH,
    "possible_duplicates": Severity.HIGH,
    "stale_deals": Severity.HIGH,
}


def truncation_note(lang: str = DEFAULT_LANG) -> str:
    return f"✂️ <i>{Translator(lang)['truncated']}</i>"


def _check_title(t: Translator, check: str, stale_days: int) -> str:
    title = t["check_titles"].get(check, check)
    return title.format(days=t.count(stale_days, "days"))


def _example(t: Translator, issue: Issue) -> str:
    name = escape(issue.record_name) if issue.record_name else t["unnamed"]
    line = f"• {name} (id {escape(issue.record_id)})"
    if issue.check == "possible_duplicates":
        related = ", ".join(escape(i) for i in issue.details.get("related_ids", []))
        why = t["duplicate_reasons"]
        reasons = t["reasons_joiner"].join(
            why[r] for r in issue.details.get("reasons", []) if r in why
        )
        line += ": " + t["duplicate_of"].format(ids=related)
        if reasons:
            line += f" ({reasons})"
    elif issue.check == "stale_deals":
        days = int(issue.details.get("days", 0))
        stage = escape(str(issue.details.get("stage") or t["unknown_stage"]))
        line += f": {t['stage_quote'].format(stage=stage)}, {t.count(days, 'days')}"
    return line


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
    """Build the Telegram report text (HTML, at most MAX_LENGTH characters)."""
    t = Translator(lang)
    today = today or date.today()
    header = [
        f"🧹 <b>{t['title'].format(date=f'{today:%d.%m.%Y}')}</b>",
        t["checked"].format(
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
        return _fit(lines, lang)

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
    return _fit(lines, lang)


def _fit(lines: list[str], lang: str = DEFAULT_LANG, limit: int = MAX_LENGTH) -> str:
    """Join lines; if too long, drop whole lines from the end and add a note.

    Cutting at line boundaries keeps every HTML tag closed (each line is balanced).
    """
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    note = truncation_note(lang)
    kept: list[str] = []
    budget = limit - len(note) - 2  # "\n\n" before the note
    for line in lines:
        candidate = "\n".join([*kept, line])
        if len(candidate) > budget:
            break
        kept.append(line)
    if not kept:  # a single enormous first line: hard cut, tags would break, so strip
        return note
    return "\n".join(kept).rstrip() + "\n\n" + note
