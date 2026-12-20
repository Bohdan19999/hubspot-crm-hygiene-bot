"""Read data from HubSpot, run all hygiene checks and print a summary.

Read-only: nothing in the CRM is changed.

Usage:
    python scripts/run_checks.py [--stale-days 30] [--examples 5]
"""

from __future__ import annotations

import argparse
import sys

from crm_hygiene.checks import DEFAULT_STALE_DAYS, run_all_checks
from crm_hygiene.config import ConfigError, load_hubspot_token
from crm_hygiene.connectors.hubspot_client import HubSpotClient, HubSpotError


def main() -> int:
    parser = argparse.ArgumentParser(description="Run read-only CRM hygiene checks.")
    parser.add_argument(
        "--stale-days",
        type=int,
        default=DEFAULT_STALE_DAYS,
        help=f"days in one stage before a deal counts as stuck (default {DEFAULT_STALE_DAYS})",
    )
    parser.add_argument(
        "--examples", type=int, default=5, help="examples to print per check (default 5)"
    )
    args = parser.parse_args()
    if args.stale_days < 0:
        parser.error("--stale-days must be >= 0")

    try:
        with HubSpotClient(load_hubspot_token()) as client:
            contacts = client.get_contacts()
            deals = client.get_deals()
    except (ConfigError, HubSpotError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    result = run_all_checks(contacts, deals, stale_days=args.stale_days)

    print(
        f"Checked {result.contacts_checked} contacts and {result.deals_checked} deals "
        f"(stale after {result.stale_days} days)"
    )
    sev = result.by_severity
    print(
        f"Issues: {result.total}  (high {sev['high']}, medium {sev['medium']}, low {sev['low']})\n"
    )

    width = max(map(len, result.counts))
    for check, count in result.counts.items():
        print(f"  {check:<{width}}  {count}")
    if result.deals_without_stage_date:
        print(
            f"\n  note: {result.deals_without_stage_date} open deal(s) have no stage "
            "entry date and were not checked for staleness"
        )

    for check, count in result.counts.items():
        if not count:
            continue
        print(f"\n{check} ({count}):")
        shown = [i for i in result.issues if i.check == check][: args.examples]
        for issue in shown:
            print(f"  [{issue.severity}] {issue.message}")
        if count > len(shown):
            print(f"  ...and {count - len(shown)} more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
