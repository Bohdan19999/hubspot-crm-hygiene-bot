"""Command line: python -m crm_hygiene run [--stale-days N] [--lang uk|en] [--no-csv]
[--dry-run]."""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from crm_hygiene.audit import run_audit
from crm_hygiene.checks import DEFAULT_STALE_DAYS
from crm_hygiene.config import (
    ConfigError,
    load_hubspot_token,
    load_portal_id,
    load_report_lang,
    load_telegram_settings,
)
from crm_hygiene.connectors.hubspot_client import HubSpotClient, HubSpotError
from crm_hygiene.csv_export import write_issues_csv
from crm_hygiene.i18n import SUPPORTED_LANGS, Translator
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
        "--dry-run",
        action="store_true",
        help="print the report and write ./crm_audit.csv instead of sending anything to Telegram",
    )
    return parser


def run(stale_days: int, dry_run: bool, lang: str | None = None, csv: bool = True) -> int:
    try:
        lang = lang or load_report_lang()
        portal_id = load_portal_id() if csv else None
        # Validate Telegram settings first, so a typo fails before the slow fetch.
        notifier = None if dry_run else TelegramNotifier(*load_telegram_settings())
        with HubSpotClient(load_hubspot_token()) as client:
            result, contacts = run_audit(client, stale_days)
        report = build_report(result, stale_days, lang=lang)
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
            return 0

        for message in messages:
            notifier.send_message(message)
        print(f"Report sent to Telegram: {result.total} issue(s).")
        if not csv:
            return 0
        if result.total == 0:
            print("No issues, so no CSV attachment.")
            return 0
        # The CSV only lives in a temporary folder that is deleted right after sending,
        # so it never lands in the working tree (or in a CI checkout).
        with tempfile.TemporaryDirectory(prefix="crm_audit_") as tmp:
            path = Path(tmp) / f"crm_audit_{date.today():%Y-%m-%d}.csv"
            rows = write_issues_csv(result, path, portal_id, contacts, lang)
            caption = Translator(lang)["csv_caption"].format(
                rows=Translator(lang).count(rows, "rows")
            )
            notifier.send_document(path, caption)
        print(f"CSV sent to Telegram: {rows} row(s).")
    except (ConfigError, HubSpotError, TelegramError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # emoji on Windows consoles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return run(args.stale_days, args.dry_run, args.lang, args.csv)
    return 2
