"""Read-only preview: counts and a few examples of contacts, deals and owners.

Usage:
    python scripts/fetch_preview.py
"""

from __future__ import annotations

import sys

from crm_hygiene.config import ConfigError, load_hubspot_token
from crm_hygiene.connectors.hubspot_client import HubSpotClient, HubSpotError
from crm_hygiene.report import mask_email

EXAMPLES = 3


def main() -> int:
    try:
        token = load_hubspot_token()
        with HubSpotClient(token) as client:
            owners = client.get_owners()
            contacts = client.get_contacts()
            deals = client.get_deals()
    except (ConfigError, HubSpotError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Owners:   {len(owners)}")
    print(f"Contacts: {len(contacts)}")
    print(f"Deals:    {len(deals)}")

    print("\nOwners (examples):")
    for o in owners[:EXAMPLES]:
        print(f"  id={o.id}  name={o.name}  email={mask_email(o.email)}")

    print("\nContacts (examples):")
    for c in contacts[:EXAMPLES]:
        name = " ".join(x for x in (c.first_name, c.last_name) if x) or "—"
        print(
            f"  id={c.id}  {name}  email={mask_email(c.email)}  "
            f"company={c.company or '—'}  stage={c.lifecycle_stage or '—'}  "
            f"owner_id={c.owner_id or '—'}"
        )

    print("\nDeals (examples):")
    for d in deals[:EXAMPLES]:
        entered = d.stage_entered_at.isoformat(timespec="seconds") if d.stage_entered_at else "—"
        print(
            f"  id={d.id}  {d.name or '—'}  amount={d.amount if d.amount is not None else '—'}"
            f"  pipeline={d.pipeline or '—'}  stage={d.stage or '—'}  "
            f"entered={entered}  owner_id={d.owner_id or '—'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
