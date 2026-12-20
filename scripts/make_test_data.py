"""Generate fictional HubSpot import files with deliberate hygiene problems.

Writes data/contacts.csv and data/deals.csv. All people, companies and email addresses are
invented. Domains are made-up company names with a real .com TLD, so they look like
real data; never send email from the portal to these contacts.

Contact owner is read from OWNER_EMAIL in .env (a user of your HubSpot portal).

Usage:
    python scripts/make_test_data.py [--owner-email you@yourportal] [--seed 42]
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

N_CONTACTS = 80
N_DUPLICATE_PAIRS = 8
N_NO_OWNER = 10
N_NO_COMPANY = 10
N_NO_LIFECYCLE = 8
N_NO_EMAIL = 3
N_DEALS = 25

FIRST_NAMES = [
    "Olena",
    "Andrii",
    "Iryna",
    "Taras",
    "Oksana",
    "Dmytro",
    "Kateryna",
    "Yurii",
    "Natalia",
    "Serhii",
    "Mariia",
    "Oleh",
    "Sofiia",
    "Maksym",
    "Daryna",
    "Ivan",
    "Anna",
    "Petro",
    "Viktoriia",
    "Roman",
    "Emma",
    "Liam",
    "Mia",
    "Noah",
]
LAST_NAMES = [
    "Kovalenko",
    "Bondar",
    "Tkachuk",
    "Moroz",
    "Lysenko",
    "Hrytsenko",
    "Savchuk",
    "Melnyk",
    "Kravets",
    "Pavlenko",
    "Rudenko",
    "Shevchuk",
    "Zinchenko",
    "Marchenko",
    "Fenwick",
    "Calloway",
    "Ashdown",
    "Brightwater",
    "Thornbury",
    "Halvorsen",
]
COMPANIES = [
    "Brightfield Labs",
    "Nordwave Systems",
    "Quillmark Studio",
    "Ferrostone Logistics",
    "Bluehollow Foods",
    "Kestrel Analytics",
    "Oakline Retail",
    "Sunmere Health",
    "Pinegate Software",
    "Redcliff Media",
    "Lumora Energy",
    "Granitepeak Finance",
]
LIFECYCLE_STAGES = [
    "Subscriber",
    "Lead",
    "Marketing Qualified Lead",
    "Sales Qualified Lead",
    "Opportunity",
    "Customer",
]
# Labels of HubSpot's default sales pipeline.
EARLY_STAGES = ["Appointment Scheduled", "Qualified To Buy"]
LATER_STAGES = [
    "Presentation Scheduled",
    "Decision Maker Bought-In",
    "Contract Sent",
    "Closed Won",
    "Closed Lost",
]
DEAL_PRODUCTS = [
    "CRM rollout",
    "Annual licence",
    "Onboarding package",
    "Data migration",
    "Support plan",
    "Pilot project",
    "Upsell seats",
    "Renewal",
]

CONTACT_FIELDS = [
    "First Name",
    "Last Name",
    "Email",
    "Company Name",
    "Lifecycle Stage",
    "Contact owner",
]
PIPELINE = "Sales Pipeline"
DEAL_FIELDS = ["Deal Name", "Pipeline", "Amount", "Deal Stage", "Close Date"]


def _slug(company: str) -> str:
    return company.lower().replace(" ", "") + ".com"


def _messy(email: str, rng: random.Random) -> str:
    """Same address, different case and surrounding whitespace."""
    local, domain = email.split("@")
    variants = [
        f"  {local.title()}@{domain.upper()}",
        f"{email.upper()}  ",
        f" {local.capitalize()}@{domain} ",
        f"\t{email.swapcase()}",
    ]
    return rng.choice(variants)


def make_contacts(rng: random.Random, owner_email: str) -> list[dict[str, str]]:
    used: set[tuple[str, str]] = set()
    contacts: list[dict[str, str]] = []
    while len(contacts) < N_CONTACTS - N_DUPLICATE_PAIRS:
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        if (first, last) in used:
            continue
        used.add((first, last))
        company = rng.choice(COMPANIES)
        contacts.append(
            {
                "First Name": first,
                "Last Name": last,
                "Email": f"{first.lower()}.{last.lower()}@{_slug(company)}",
                "Company Name": company,
                "Lifecycle Stage": rng.choice(LIFECYCLE_STAGES),
                "Contact owner": owner_email,
            }
        )

    # Disjoint groups of indices, so each problem is counted exactly once.
    idx = list(range(len(contacts)))
    rng.shuffle(idx)
    groups: dict[str, list[int]] = {}
    for name, size in [
        ("dup", N_DUPLICATE_PAIRS),
        ("no_owner", N_NO_OWNER),
        ("no_company", N_NO_COMPANY),
        ("no_lifecycle", N_NO_LIFECYCLE),
        ("no_email", N_NO_EMAIL),
    ]:
        groups[name], idx = idx[:size], idx[size:]

    for i in groups["no_owner"]:
        contacts[i]["Contact owner"] = ""
    for i in groups["no_company"]:
        contacts[i]["Company Name"] = ""
    for i in groups["no_lifecycle"]:
        contacts[i]["Lifecycle Stage"] = ""
    for i in groups["no_email"]:
        contacts[i]["Email"] = ""

    duplicates = []
    for i in groups["dup"]:
        twin = dict(contacts[i])
        twin["Email"] = _messy(contacts[i]["Email"], rng)
        duplicates.append(twin)
    contacts.extend(duplicates)
    rng.shuffle(contacts)
    return contacts


def make_deals(rng: random.Random, today: date) -> list[dict[str, str]]:
    deals = []
    for n in range(N_DEALS):
        stage = rng.choice(EARLY_STAGES) if n < 12 else rng.choice(LATER_STAGES)
        company = rng.choice(COMPANIES)
        deals.append(
            {
                "Deal Name": f"{company} – {rng.choice(DEAL_PRODUCTS)}",
                "Pipeline": PIPELINE,
                "Amount": str(rng.randrange(500, 50_000, 250)),
                "Deal Stage": stage,
                "Close Date": (today + timedelta(days=rng.randint(-30, 120))).isoformat(),
            }
        )
    rng.shuffle(deals)
    return deals


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)


def _summary(contacts: list[dict[str, str]], deals: list[dict[str, str]]) -> None:
    norm = [c["Email"].strip().lower() for c in contacts if c["Email"].strip()]
    dup_pairs = len(norm) - len(set(norm))
    print(f"contacts: {len(contacts)}")
    print(f"  duplicate email pairs: {dup_pairs}")
    print(f"  no owner:     {sum(not c['Contact owner'] for c in contacts)}")
    print(f"  no company:   {sum(not c['Company Name'] for c in contacts)}")
    print(f"  no lifecycle: {sum(not c['Lifecycle Stage'] for c in contacts)}")
    print(f"  no email:     {sum(not c['Email'] for c in contacts)}")
    early = sum(d["Deal Stage"] in EARLY_STAGES for d in deals)
    print(f"deals: {len(deals)} (early stages: {early})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    load_dotenv(DATA_DIR.parent / ".env")
    parser.add_argument(
        "--owner-email",
        default=os.getenv("OWNER_EMAIL", "").strip(),
        help="Contact owner for non-ownerless rows (default: OWNER_EMAIL "
        "from .env); must be a user of your HubSpot portal.",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not args.owner_email:
        sys.exit("OWNER_EMAIL is not set: add it to .env or pass --owner-email.")

    rng = random.Random(args.seed)
    contacts = make_contacts(rng, args.owner_email)
    deals = make_deals(rng, date.today())

    DATA_DIR.mkdir(exist_ok=True)
    _write(DATA_DIR / "contacts.csv", CONTACT_FIELDS, contacts)
    _write(DATA_DIR / "deals.csv", DEAL_FIELDS, deals)
    print(f"Wrote {DATA_DIR / 'contacts.csv'} and {DATA_DIR / 'deals.csv'}")
    _summary(contacts, deals)


if __name__ == "__main__":
    main()
