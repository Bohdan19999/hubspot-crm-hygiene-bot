"""Turn check results into a Telegram-ready report in Ukrainian.

The report is Telegram HTML (parse_mode=HTML): every value from the CRM is escaped.
It contains only names and record IDs, never email addresses.
"""

from __future__ import annotations

from datetime import date
from html import escape

from crm_hygiene.checks import CheckResult, Issue, Severity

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

RECOMMENDATIONS = {
    "possible_duplicates": "Перегляньте можливі дублікати й об'єднайте ті, що справді "
                           "є однією людиною.",
    "contacts_missing_email": "Знайдіть email для контактів без нього, інакше з ними "
                              "неможливо зв'язатися.",
    "stale_deals": "Пройдіться з власниками по угодах без руху: оновіть стадію, "
                   "заплануйте наступний крок або закрийте угоду.",
    "contacts_without_owner": "Призначте власника контактам без нього, щоб ними "
                              "хтось займався.",
    "contacts_missing_lifecycle_stage": "Заповніть стадію життєвого циклу, щоб контакти "
                                        "потрапляли у правильні звіти.",
    "contacts_missing_company": "Додайте компанію контактам без неї.",
}

TRUNCATION_NOTE = ("✂️ <i>Звіт скорочено через ліміт Telegram. Повний текст: "
                   "python -m crm_hygiene run --dry-run</i>")


def plural_uk(n: int, one: str, few: str, many: str) -> str:
    """Ukrainian plural form: 1 контакт, 2 контакти, 5 контактів, 11 контактів, 21 контакт."""
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _count(n: int, one: str, few: str, many: str) -> str:
    return f"{n} {plural_uk(n, one, few, many)}"


def _check_title(check: str, stale_days: int) -> str:
    return {
        "contacts_without_owner": "Контакти без власника",
        "contacts_missing_company": "Контакти без компанії",
        "contacts_missing_lifecycle_stage": "Контакти без стадії життєвого циклу",
        "contacts_missing_email": "Контакти без email",
        "possible_duplicates": "Можливі дублікати контактів",
        "stale_deals": f"Угоди без руху понад {_count(stale_days, 'день', 'дні', 'днів')}",
    }.get(check, check)


def _example(issue: Issue) -> str:
    name = escape(issue.record_name) if issue.record_name else "Без імені"
    line = f"• {name} (id {escape(issue.record_id)})"
    if issue.check == "possible_duplicates":
        related = ", ".join(escape(i) for i in issue.details.get("related_ids", []))
        why = {"email": "той самий email", "name_company": "те саме ім'я й компанія"}
        reasons = " і ".join(why[r] for r in issue.details.get("reasons", []) if r in why)
        line += f": збіг з id {related}"
        if reasons:
            line += f" ({reasons})"
    elif issue.check == "stale_deals":
        days = int(issue.details.get("days", 0))
        stage = escape(str(issue.details.get("stage") or "невідома стадія"))
        line += f": «{stage}», {_count(days, 'день', 'дні', 'днів')}"
    return line


def mask_email(email: str | None) -> str:
    """Hide the local part of an address: 'anna@x.com' -> 'a***@x.com'."""
    if not email or not email.strip():
        return "—"
    local, sep, domain = email.strip().partition("@")
    if not sep:
        return local[:1] + "***"
    return f"{local[:1]}***@{domain}"


def build_report(result: CheckResult, stale_days: int, today: date | None = None) -> str:
    """Build the Telegram report text (HTML, at most MAX_LENGTH characters)."""
    today = today or date.today()
    header = [
        f"🧹 <b>Аудит CRM · {today:%d.%m.%Y}</b>",
        (f"Перевірено {_count(result.contacts_checked, 'контакт', 'контакти', 'контактів')} "
         f"і {_count(result.deals_checked, 'угоду', 'угоди', 'угод')}"),
    ]
    no_date_note = []
    if result.deals_without_stage_date:
        n = result.deals_without_stage_date
        no_date_note = [(f"ℹ️ {_count(n, 'відкрита угода', 'відкриті угоди', 'відкритих угод')} "
                         "без дати входу в стадію: їх не перевірено на застій.")]

    if result.total == 0:
        lines = [*header, "", "✅ <b>Проблем не знайдено.</b> CRM в порядку, так тримати!",
                 *([""] + no_date_note if no_date_note else [])]
        return _fit("\n".join(lines).split("\n"))

    sev = result.by_severity
    lines = [
        *header,
        (f"Знайдено проблем: <b>{result.total}</b> "
         f"(🔴 {sev.get('high', 0)} · 🟠 {sev.get('medium', 0)} · 🟡 {sev.get('low', 0)})"),
    ]

    checks = sorted(result.counts, key=lambda c: SEVERITY_ORDER[CHECK_SEVERITY.get(
        c, Severity.LOW)])
    for check in (c for c in checks if result.counts[c]):
        count = result.counts[check]
        emoji = SEVERITY_EMOJI[CHECK_SEVERITY.get(check, Severity.LOW)]
        lines += ["", f"{emoji} <b>{_check_title(check, stale_days)}: {count}</b>"]
        examples = [i for i in result.issues if i.check == check][:EXAMPLES_PER_CHECK]
        lines += [_example(i) for i in examples]
        if count > len(examples):
            lines.append(f"…і ще {count - len(examples)}")

    clean = [_check_title(c, stale_days) for c in checks if not result.counts[c]]
    if clean:
        clean_list = ", ".join(t[:1].lower() + t[1:] for t in clean)
        lines += ["", f"✅ Без проблем: {clean_list}."]

    if no_date_note:
        lines += ["", *no_date_note]

    todo = [RECOMMENDATIONS[c] for c in checks if result.counts[c] and c in RECOMMENDATIONS]
    lines += ["", "💡 <b>Що робити:</b>"]
    lines += [f"{n}. {text}" for n, text in enumerate(todo, 1)]
    lines += ["", "<i>Бот лише читає CRM і нічого в ній не змінює.</i>"]
    return _fit(lines)


def _fit(lines: list[str], limit: int = MAX_LENGTH) -> str:
    """Join lines; if too long, drop whole lines from the end and add a note.

    Cutting at line boundaries keeps every HTML tag closed (each line is balanced).
    """
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    kept: list[str] = []
    budget = limit - len(TRUNCATION_NOTE) - 2  # "\n\n" before the note
    for line in lines:
        candidate = "\n".join([*kept, line])
        if len(candidate) > budget:
            break
        kept.append(line)
    if not kept:  # a single enormous first line: hard cut, tags would break, so strip
        return TRUNCATION_NOTE
    return "\n".join(kept).rstrip() + "\n\n" + TRUNCATION_NOTE
