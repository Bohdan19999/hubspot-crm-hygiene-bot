"""Report texts in every supported language, plus plural rules.

report.py holds the layout and logic once; this module holds only words. Texts are
plain strings with str.format placeholders. Emoji and HTML tags that shape the layout
stay in report.py. Noun forms are tuples whose length matches the language's plural
rule: 3 forms for Ukrainian (1 / 2-4 / 5+), 2 forms for English (1 / other).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from crm_hygiene.models import ContactHistory

DEFAULT_LANG = "en"
SUPPORTED_LANGS = ("en", "uk")


def plural_uk(n: int, one: str, few: str, many: str) -> str:
    """Ukrainian plural form: 1 контакт, 2 контакти, 5 контактів, 11 контактів, 21 контакт."""
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def plural_en(n: int, one: str, other: str) -> str:
    """English plural form: 1 contact, 0 contacts, 2 contacts."""
    return one if abs(n) == 1 else other


PLURAL_RULES: dict[str, Callable[..., str]] = {"uk": plural_uk, "en": plural_en}

TEXTS: dict[str, dict[str, Any]] = {
    "uk": {
        "title": "Аудит CRM · {date}",
        "checked": "Перевірено {contacts} і {deals}",
        "checked_with_companies": "Перевірено {contacts}, {companies} і {deals}",
        "companies": ("компанію", "компанії", "компаній"),
        "contacts": ("контакт", "контакти", "контактів"),
        "deals": ("угоду", "угоди", "угод"),
        "days": ("день", "дні", "днів"),
        "open_deals": ("відкрита угода", "відкриті угоди", "відкритих угод"),
        "issues_found": "Знайдено проблем",
        "no_issues": "Проблем не знайдено.",
        "no_issues_tail": "CRM в порядку, так тримати!",
        "no_stage_date": "{count} без дати входу в стадію: їх не перевірено на застій.",
        "check_titles": {
            "contacts_without_owner": "Контакти без власника",
            "deactivated_owner": "Записи з деактивованим власником",
            "contacts_missing_company": "Контакти без компанії",
            "contacts_missing_lifecycle_stage": "Контакти без стадії життєвого циклу",
            "contacts_missing_email": "Контакти без email",
            "possible_duplicates": "Можливі дублікати контактів",
            "stale_deals": "Угоди без руху понад {days}",
        },
        "and_more": "…і ще {n}",
        "no_problems_in": "Без проблем",
        "what_to_do": "Що робити:",
        "recommendations": {
            "possible_duplicates": "Перегляньте можливі дублікати й об'єднайте ті, що "
            "справді є однією людиною.",
            "contacts_missing_email": "Знайдіть email для контактів без нього, інакше з ними "
            "неможливо зв'язатися.",
            "stale_deals": "Пройдіться з власниками по угодах без руху: оновіть стадію, "
            "заплануйте наступний крок або закрийте угоду.",
            "contacts_without_owner": "Призначте власника контактам без нього, щоб ними "
            "хтось займався.",
            "deactivated_owner": "Передайте записи деактивованих власників активним "
            "співробітникам: зараз ними ніхто не займається.",
            "contacts_missing_lifecycle_stage": "Заповніть стадію життєвого циклу, щоб "
            "контакти потрапляли у правильні звіти.",
            "contacts_missing_company": "Додайте компанію контактам без неї.",
        },
        "read_only": "Бот лише читає CRM і нічого в ній не змінює.",
        "unnamed": "Без імені",
        "duplicate_of": "збіг з id {ids}",
        "history": "угоди: {deals} · нотатки: {notes} · зустрічі: {meetings} · "
        "задачі: {tasks} · остання активність: {last}",
        "no_activity": "немає",
        "main_record": "імовірно головний",
        "duplicate_reasons": {
            "email": "той самий email",
            "name_company": "те саме ім'я й компанія",
        },
        "reasons_joiner": " і ",
        "record_types": {"contact": "контакт", "company": "компанія", "deal": "угода"},
        "deactivated_owner": "{type}, власник {owner}",
        "stage_quote": "«{stage}»",
        "unknown_stage": "невідома стадія",
        "no_active_owner": "без активного власника",
        "no_next_action": "без наступної дії",
        "next_action": "наступна дія {date}",
        "rows": ("рядок", "рядки", "рядків"),
        "csv_caption": "📎 Повний список проблем у CSV: {rows}.",
        "csv_details": {
            "contacts_without_owner": "немає власника",
            "contacts_missing_company": "немає компанії",
            "contacts_missing_lifecycle_stage": "немає стадії життєвого циклу",
            "contacts_missing_email": "немає email",
        },
        "csv_duplicate": "можливий дублікат ({reasons}); контактів у групі: {size}",
        "csv_deactivated_owner": "власника деактивовано: {owner}",
        "csv_stale": "стадія «{stage}»: {days} (ліміт {limit})",
        "owner_title": "Ваші записи для виправлення · {date}",
        "owner_intro": "{name}, у вас {records} з проблемами",
        "owner_footer": "Це ваш особистий список: тут лише записи, де ви власник. "
        "Бот лише читає CRM і нічого в ній не змінює.",
        "records": ("запис", "записи", "записів"),
        "owners": ("власнику", "власникам", "власникам"),
        "owners_sent": "Особисті списки надіслано {owners}.",
        "owners_unrouted": "Власників без налаштованого чату: {n}, їхні записи лише в цьому звіті.",
        "owner_csv_caption": "📎 Ваші записи у CSV: {rows}.",
    },
    "en": {
        "title": "CRM audit · {date}",
        "checked": "Checked {contacts} and {deals}",
        "checked_with_companies": "Checked {contacts}, {companies} and {deals}",
        "companies": ("company", "companies"),
        "contacts": ("contact", "contacts"),
        "deals": ("deal", "deals"),
        "days": ("day", "days"),
        "open_deals": ("open deal", "open deals"),
        "issues_found": "Issues found",
        "no_issues": "No issues found.",
        "no_issues_tail": "The CRM is in good shape, keep it up!",
        "no_stage_date": "Open deals without a stage entry date, not checked for staleness: {n}.",
        "check_titles": {
            "contacts_without_owner": "Contacts without owner",
            "deactivated_owner": "Records with a deactivated owner",
            "contacts_missing_company": "Contacts without company",
            "contacts_missing_lifecycle_stage": "Contacts without lifecycle stage",
            "contacts_missing_email": "Contacts without email",
            "possible_duplicates": "Possible duplicate contacts",
            "stale_deals": "Deals with no movement for over {days}",
        },
        "and_more": "…and {n} more",
        "no_problems_in": "No issues",
        "what_to_do": "What to do:",
        "recommendations": {
            "possible_duplicates": "Review possible duplicates and merge the ones that are "
            "the same person.",
            "contacts_missing_email": "Find an email for contacts without one, or they "
            "can't be reached.",
            "stale_deals": "Go through stalled deals with their owners: update the stage, "
            "plan a next step or close the deal.",
            "contacts_without_owner": "Assign an owner to unowned contacts so someone follows up.",
            "deactivated_owner": "Reassign records of deactivated owners to active "
            "teammates: nobody is working on them now.",
            "contacts_missing_lifecycle_stage": "Set a lifecycle stage so contacts show up "
            "in the right reports.",
            "contacts_missing_company": "Add a company to contacts without one.",
        },
        "read_only": "The bot only reads the CRM and never changes anything in it.",
        "unnamed": "No name",
        "duplicate_of": "matches id {ids}",
        "history": "deals: {deals} · notes: {notes} · meetings: {meetings} · "
        "tasks: {tasks} · last activity: {last}",
        "no_activity": "none",
        "main_record": "suggested main record",
        "duplicate_reasons": {"email": "same email", "name_company": "same name and company"},
        "reasons_joiner": " and ",
        "record_types": {"contact": "contact", "company": "company", "deal": "deal"},
        "deactivated_owner": "{type}, owner {owner}",
        "stage_quote": "“{stage}”",
        "unknown_stage": "unknown stage",
        "no_active_owner": "no active owner",
        "no_next_action": "no next action",
        "next_action": "next action {date}",
        "rows": ("row", "rows"),
        "csv_caption": "📎 Full list of issues as CSV: {rows}.",
        "csv_details": {
            "contacts_without_owner": "no owner",
            "contacts_missing_company": "no company",
            "contacts_missing_lifecycle_stage": "no lifecycle stage",
            "contacts_missing_email": "no email",
        },
        "csv_duplicate": "possible duplicate ({reasons}); group of {size} contacts",
        "csv_deactivated_owner": "owner deactivated: {owner}",
        "csv_stale": "stage '{stage}' for {days} (limit {limit})",
        "owner_title": "Your records to fix · {date}",
        "owner_intro": "{name}, you have {records} with issues",
        "owner_footer": "This is your personal list: only records you own. "
        "The bot only reads the CRM and never changes anything in it.",
        "records": ("record", "records"),
        "owners": ("owner", "owners"),
        "owners_sent": "Personal lists sent to {owners}.",
        "owners_unrouted": "Owners with no chat set up: {n}; their records are only in this report.",
        "owner_csv_caption": "📎 Your records as CSV: {rows}.",
    },
}


class Translator:
    """Texts and plural rules for one language."""

    def __init__(self, lang: str = DEFAULT_LANG) -> None:
        if lang not in SUPPORTED_LANGS:
            raise ValueError(
                f"Unsupported report language {lang!r}; use one of: {', '.join(SUPPORTED_LANGS)}"
            )
        self.lang = lang
        self._texts = TEXTS[lang]
        self._plural = PLURAL_RULES[lang]

    def __getitem__(self, key: str) -> Any:
        return self._texts[key]

    def count(self, n: int, noun: str) -> str:
        """'5' + the right form of `noun` for this language: '5 контактів', '1 contact'."""
        return f"{n} {self._plural(n, *self._texts[noun])}"

    def history(self, h: ContactHistory) -> str:
        """'deals: 2 · notes: 3 · ... · last activity: 10.12.2026'."""
        last = f"{h.last_activity_at:%d.%m.%Y}" if h.last_activity_at else self["no_activity"]
        return self["history"].format(
            deals=h.deals, notes=h.notes, meetings=h.meetings, tasks=h.tasks, last=last
        )
