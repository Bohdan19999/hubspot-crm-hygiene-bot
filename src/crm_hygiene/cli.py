"""Command line: python -m crm_hygiene run [--stale-days N] [--lang uk|en] [--dry-run]."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from crm_hygiene.checks import DEFAULT_STALE_DAYS, run_all_checks
from crm_hygiene.config import (
    ConfigError,
    load_hubspot_token,
    load_report_lang,
    load_telegram_settings,
)
from crm_hygiene.connectors.hubspot_client import HubSpotClient, HubSpotError
from crm_hygiene.i18n import SUPPORTED_LANGS
from crm_hygiene.report import build_report
from crm_hygiene.telegram_notifier import TelegramError, TelegramNotifier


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
    run.add_argument("--stale-days", type=_non_negative_int, default=DEFAULT_STALE_DAYS,
                     help=f"days in one stage before a deal counts as stuck "
                          f"(default {DEFAULT_STALE_DAYS})")
    run.add_argument("--lang", choices=SUPPORTED_LANGS, default=None,
                     help="report language (default: REPORT_LANG from .env, else uk)")
    run.add_argument("--dry-run", action="store_true",
                     help="print the report instead of sending it to Telegram")
    return parser


def run(stale_days: int, dry_run: bool, lang: str | None = None) -> int:
    try:
        lang = lang or load_report_lang()
        # Validate Telegram settings first, so a typo fails before the slow fetch.
        notifier = None if dry_run else TelegramNotifier(*load_telegram_settings())
        with HubSpotClient(load_hubspot_token()) as client:
            contacts = client.get_contacts()
            deals = client.get_deals()
        result = run_all_checks(contacts, deals, stale_days=stale_days)
        report = build_report(result, stale_days, lang=lang)
        if notifier is None:
            print(report)
            print(f"\n[dry-run] {len(report)} characters, nothing sent.", file=sys.stderr)
        else:
            notifier.send_message(report)
            print(f"Report sent to Telegram: {result.total} issue(s).")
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
        return run(args.stale_days, args.dry_run, args.lang)
    return 2
