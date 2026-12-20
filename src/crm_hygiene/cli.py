"""Command line: python -m crm_hygiene run [--stale-days N] [--lang uk|en] [--no-csv]
[--no-owner-reports] [--dry-run]."""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from crm_hygiene.audit import run_audit
from crm_hygiene.checks import DEFAULT_STALE_DAYS, CheckResult
from crm_hygiene.config import (
    ConfigError,
    load_hubspot_token,
    load_owner_routes,
    load_portal_id,
    load_report_lang,
    load_telegram_settings,
)
from crm_hygiene.connectors.hubspot_client import HubSpotClient, HubSpotError
from crm_hygiene.csv_export import write_issues_csv
from crm_hygiene.i18n import SUPPORTED_LANGS, Translator
from crm_hygiene.models import Contact
from crm_hygiene.owner_reports import (
    OwnerSplit,
    build_owner_report,
    delivery_note,
    mask_chat,
    split_by_owner,
)
from crm_hygiene.report import build_report, split_message
from crm_hygiene.telegram_notifier import TelegramError, TelegramNotifier

DRY_RUN_CSV = Path("crm_audit.csv")


def _non_negative_int(value: str) -> int:
    n = int(value)
    if n < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return n


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m crm_hygiene",
        description="Read-only CRM hygiene audit with a Telegram report.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="audit the CRM and send the report")
    run.add_argument(
        "--stale-days",
        type=_non_negative_int,
        default=DEFAULT_STALE_DAYS,
        help=f"days in one stage before a deal counts as stuck (default {DEFAULT_STALE_DAYS})",
    )
    run.add_argument(
        "--lang",
        choices=SUPPORTED_LANGS,
        default=None,
        help="report language (default: REPORT_LANG from .env, else en)",
    )
    run.add_argument(
        "--no-csv",
        dest="csv",
        action="store_false",
        help="don't attach the full list of issues as CSV",
    )
    run.add_argument(
        "--no-owner-reports",
        dest="owner_reports",
        action="store_false",
        help="send only the shared report, even if OWNER_ROUTES is set",
    )
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="print the reports and write ./crm_audit.csv instead of sending anything to Telegram",
    )
    return parser


def run(
    stale_days: int,
    dry_run: bool,
    lang: str | None = None,
    csv: bool = True,
    owner_reports: bool = True,
) -> int:
    try:
        lang = lang or load_report_lang()
        portal_id = load_portal_id() if csv else None
        routes = load_owner_routes() if owner_reports else {}
        # Validate Telegram settings first, so a typo fails before the slow fetch.
        token, chat_id = (None, None) if dry_run else load_telegram_settings()
        notifier = None if dry_run else TelegramNotifier(token, chat_id)
        with HubSpotClient(load_hubspot_token()) as client:
            result, contacts = run_audit(client, stale_days)
            owners = client.get_owners() if routes else []
        split = split_by_owner(result, routes, owners) if routes else None
        report = build_report(result, stale_days, lang=lang)
        if split is not None:
            report += "\n\n" + delivery_note(
                len(split.reports), len(split.unrouted_owner_ids), lang
            )
        messages = split_message(report)

        if notifier is None:
            print(report)
            print(
                f"\n[dry-run] {len(report)} characters in {len(messages)} message(s), "
                "nothing sent.",
                file=sys.stderr,
            )
            if csv:
                rows = write_issues_csv(result, DRY_RUN_CSV, portal_id, contacts, lang)
                print(
                    f"[dry-run] CSV with {rows} row(s) written to {DRY_RUN_CSV.resolve()}",
                    file=sys.stderr,
                )
            if split is not None:
                _print_owner_reports(split, lang)
            return 0

        for message in messages:
            notifier.send_message(message)
        print(f"Report sent to Telegram: {result.total} issue(s).")
        if csv and result.total == 0:
            print("No issues, so no CSV attachment.")
        elif csv:
            rows = _send_csv(notifier, result, portal_id, contacts, lang, "csv_caption")
            print(f"CSV sent to Telegram: {rows} row(s).")
        if split is not None:
            return _send_owner_reports(split, token, portal_id, contacts, lang, csv)
    except (ConfigError, HubSpotError, TelegramError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def _send_csv(
    notifier: TelegramNotifier,
    result: CheckResult,
    portal_id: str | None,
    contacts: Sequence[Contact],
    lang: str,
    caption_key: str,
) -> int:
    """Send the issues of `result` as a CSV file; return the number of rows."""
    t = Translator(lang)
    # The CSV only lives in a temporary folder that is deleted right after sending,
    # so it never lands in the working tree (or in a CI checkout).
    with tempfile.TemporaryDirectory(prefix="crm_audit_") as tmp:
        path = Path(tmp) / f"crm_audit_{date.today():%Y-%m-%d}.csv"  # noqa: DTZ011
        rows = write_issues_csv(result, path, portal_id, contacts, lang)
        notifier.send_document(path, t[caption_key].format(rows=t.count(rows, "rows")))
    return rows


def _warn_routes(split: OwnerSplit) -> None:
    if split.unknown_routes:
        print(
            f"Warning: {len(split.unknown_routes)} owner route(s) match no active HubSpot "
            "owner; check OWNER_ROUTES.",
            file=sys.stderr,
        )


def _print_owner_reports(split: OwnerSplit, lang: str) -> None:
    _warn_routes(split)
    for owner in split.reports:
        print(
            f"\n[dry-run] personal report for owner {owner.owner_id} "
            f"-> chat {mask_chat(owner.chat_id)}, {owner.result.total} issue(s):",
            file=sys.stderr,
        )
        print(build_owner_report(owner, lang=lang))
    print(
        f"[dry-run] {len(split.reports)} personal report(s), "
        f"{len(split.unrouted_owner_ids)} owner(s) with issues have no route.",
        file=sys.stderr,
    )


def _send_owner_reports(
    split: OwnerSplit,
    token: str,
    portal_id: str | None,
    contacts: Sequence[Contact],
    lang: str,
    csv: bool,
) -> int:
    """Send each owner their list. One failing chat doesn't stop the others."""
    _warn_routes(split)
    failed = 0
    for owner in split.reports:
        notifier = TelegramNotifier(token, owner.chat_id)
        try:
            for message in split_message(build_owner_report(owner, lang=lang)):
                notifier.send_message(message)
            if csv:
                _send_csv(notifier, owner.result, portal_id, contacts, lang, "owner_csv_caption")
        except TelegramError as exc:
            failed += 1
            print(f"Error: personal report for owner {owner.owner_id}: {exc}", file=sys.stderr)
    print(f"Personal reports sent: {len(split.reports) - failed} of {len(split.reports)}.")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # emoji on Windows consoles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return run(args.stale_days, args.dry_run, args.lang, args.csv, args.owner_reports)
    return 2
