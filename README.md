# hubspot-crm-hygiene-bot

A read-only weekly audit of a HubSpot portal that posts a short CRM hygiene report to Telegram.

[![Tests](https://github.com/Bohdan19999/hubspot-crm-hygiene-bot/actions/workflows/tests.yml/badge.svg)](https://github.com/Bohdan19999/hubspot-crm-hygiene-bot/actions/workflows/tests.yml)

## Problem

CRM data decays quietly. Duplicate contacts, records with no owner, missing key fields and deals that have not moved in weeks all make pipeline reports and outreach worse. In small teams on HubSpot's free tier, nobody owns cleanup, and the problems surface only once a forecast is already wrong.

## Solution

A small Python CLI that runs every Monday on GitHub Actions (or by hand) and:

1. Reads contacts, companies, deals, deal pipelines and owners from HubSpot through a Private App token.
2. Runs seven hygiene checks:
   - **Possible duplicates:** the same email after normalization (trimmed, case-insensitive), or the same first name + last name + company. Always first in the report. Each record in a group is shown with its history (number of deals, notes, meetings and tasks, date of last activity), and the one with the most history is marked as the suggested main record.
   - **Contacts without an owner.**
   - **Deactivated owners:** contacts, companies and deals assigned to someone whose HubSpot user has been deactivated. They look owned, but nobody works on them.
   - **Contacts without email, company or lifecycle stage** (three separate checks).
   - **Stale deals:** open deals (not Closed Won / Closed Lost) in the same stage for more than N days (default 30). The most urgent come first: deals with no active owner and no next action, then deals with no next action, then the rest. A next action is a future meeting or an open task due in the future, linked to the deal.
3. Sends a short report in English (or Ukrainian) to a Telegram chat: counts by severity, up to three examples per check and what to do next. A report longer than Telegram allows is split into several messages.

**It never creates, edits or deletes anything in the CRM.**

## Report language

The report can be in English (`en`, the default) or Ukrainian (`uk`). Set `REPORT_LANG` in `.env`, or override it for one run with `--lang`:

```bash
python -m crm_hygiene run --lang uk --dry-run
```

All report texts live in [`i18n.py`](src/crm_hygiene/i18n.py). Each language has its own plural rules (1 contact / 2 contacts; 1 контакт / 2 контакти / 5 контактів), and the report layout and logic are shared. The CSV caption and its `details` column use the same language as the report. The weekly GitHub Actions run sets `REPORT_LANG: en`.

Example English report (Telegram renders `<b>` as bold and `<i>` as italics):

```
🧹 <b>CRM audit · 17.12.2026</b>
Checked 6 contacts, 2 companies and 4 deals
Issues found: <b>10</b> (🔴 5 · 🟠 4 · 🟡 1)

🔴 <b>Possible duplicate contacts: 1</b>
• Emma Halvorsen (id 101): matches id 102 (same name and company)
   ◦ id 102: deals: 2 · notes: 5 · meetings: 3 · tasks: 1 · last activity: 12.12.2026 ⭐ suggested main record
   ◦ id 101: deals: 0 · notes: 1 · meetings: 0 · tasks: 0 · last activity: 10.07.2026

🔴 <b>Contacts without email: 1</b>
• Natalia Testova (id 103)

🔴 <b>Deals with no movement for over 30 days: 3</b>
• Oakline Retail – Renewal (id 301): “Contract Sent”, 64 days, no active owner, no next action
• Nordwave Systems – Pilot (id 302): “Qualified To Buy”, 41 days, no next action
• Kestrel Analytics – Expansion (id 303): “Presentation Scheduled”, 52 days, next action 23.12.2026

🟠 <b>Contacts without owner: 1</b>
• Taras Prykladenko (id 104)

🟠 <b>Records with a deactivated owner: 3</b>
• Oakline Retail – Renewal (id 301): deal, owner Former Teammate
• Oakline Retail (id 201): company, owner Former Teammate
• Oleh Zrazkovyi (id 106): contact, owner Former Teammate

🟡 <b>Contacts without company: 1</b>
• Iryna Vyhadana (id 105)

✅ No issues: contacts without lifecycle stage.

💡 <b>What to do:</b>
1. Review possible duplicates and merge the ones that are the same person.
2. Find an email for contacts without one, or they can't be reached.
3. Go through stalled deals with their owners: update the stage, plan a next step or close the deal.
4. Assign an owner to unowned contacts so someone follows up.
5. Reassign records of deactivated owners to active teammates: nobody is working on them now.
6. Add a company to contacts without one.

<i>The bot only reads the CRM and never changes anything in it.</i>
```

All names in the example are made up.

## Full list of issues as CSV

The Telegram message shows at most three examples per check. The full list goes right after it as a CSV attachment:

| Column | Content |
|---|---|
| `check`, `severity` | which check found it and how serious it is |
| `record_type`, `record_id` | `contact`, `company` or `deal`, and its HubSpot ID |
| `name` | contact, company or deal name |
| `details` | what is wrong, in the report language (for duplicates, also the history of that record), e.g. `no owner`, `stage 'Qualified To Buy' for 45 days (limit 30)` |
| `hubspot_url` | link to the record in HubSpot (empty without `HUBSPOT_PORTAL_ID`) |
| `group_id` | the same value (`dup-1`, `dup-2`, …) for every contact in one duplicate group |
| `has_next_action` | stale deals: `yes` or `no` |
| `next_action_date` | stale deals: date of the nearest future meeting or open task, as `YYYY-MM-DD` (UTC) |
| `priority` | `1` is the most urgent, see below; empty for checks without a priority |

**Priority** is `1` for every duplicate. For stale deals it is:

| `priority` | Stale deal |
|---|---|
| `1` | no owner (or a deactivated one) and no next action |
| `2` | has an owner, but no next action |
| `3` | a next action is planned |


- **One row per issue,** except duplicates: each contact in a duplicate group gets its own row.
- **No email addresses or other contact details,** only IDs, names and the problem.
- **Excel-friendly:** UTF-8 with BOM, so Cyrillic names display correctly in Excel.
- **Safe to open in a spreadsheet:** values starting with `=`, `+`, `-` or `@` get a leading apostrophe, so they can't run as formulas.
- **Record links:** set the optional `HUBSPOT_PORTAL_ID` in `.env` to your Hub ID, the number in `app.hubspot.com/contacts/<Hub ID>/...`.
- **`--dry-run`** writes the file to `./crm_audit.csv` (git-ignored) and sends nothing.
- **A normal run** writes the file to a temporary folder, sends it and deletes it. Nothing is left in the working tree or in the CI checkout.
- **`--no-csv`** turns the attachment off. If no issues are found, no file is sent.

## Personal report for each owner

The shared report tells the team lead what is wrong. To get it fixed, each owner can also get a private message with **only the records they own**, plus their own CSV.

- **Who owns an issue:** the contact's or deal's HubSpot owner; for a duplicate group, the owner of its first contact.
- **Who gets a personal report:** every owner with at least one issue and a Telegram chat in the owner routes.
- **Everything else stays in the shared report only:** owners without a route, records without an owner, and records of deactivated owners. The shared report still lists everything, and ends with a line saying how many owners got their own list and how many have no chat set up.
- **One failing chat doesn't stop the others.** The run reports which owner failed and exits with code 1.

Set the routes in `.env` (or as a GitHub secret). The key is a HubSpot owner ID or the owner's email; the value is the Telegram chat ID of that person's private chat with the bot (they must press **Start** in the bot once, or Telegram refuses the message):

```
OWNER_ROUTES=111111111=200000001, olena.demo@example.com=200000002
```

Or keep them in a JSON file, like [examples/owner_routes.example.json](examples/owner_routes.example.json) (made-up data), and point `OWNER_ROUTES_FILE` at it. `owner_routes.json` is git-ignored. If both are set, `OWNER_ROUTES` wins for the same key. Routes that match no active owner are reported as a warning.

```bash
python -m crm_hygiene run --dry-run              # also prints every personal report; chat IDs masked
python -m crm_hygiene run --no-owner-reports     # shared report only, even with routes set
```

Without routes, the bot behaves exactly as before and doesn't even read the owner list.

## Security and limitations

**Security**

- **Read-only token.** The HubSpot Private App only gets read scopes: `crm.objects.contacts.read`, `crm.objects.companies.read`, `crm.objects.deals.read`, `crm.objects.owners.read`. Even a bug in the code could not change CRM data.
- **Read-only code.** The HubSpot client sends `GET` requests, plus `POST` to HubSpot's `…/batch/read` endpoints, which only read (the record IDs travel in the request body). It refuses to `POST` anywhere else, and there is no create, update or delete code path.
- **Secrets stay out of the repo.** Locally they live in `.env` (git-ignored); in CI they come from GitHub Actions Secrets. The git history has been scanned for tokens and `.env` files.
- **Tokens never reach logs or errors.** The HubSpot token is sent only in the `Authorization` header. The Telegram bot token is part of the API URL, so `httpx` request logging is capped at `WARNING`, error messages are built from the API's description only, and the token is scrubbed from them.
- **Least-privilege CI.** Workflows run with `permissions: contents: read` and do not keep the checkout credentials.
- **No email addresses in the report.** It shows names and record IDs only; the console preview script masks emails (`a***@x.com`).

**Limitations**

- **Names do go to Telegram.** Send the report to a private chat or a closed group, not a public channel. Personal reports go to each owner's own chat and only hold their records.
- **HubSpot merges contacts with the same email on import,** so exact-email duplicates rarely exist in HubSpot. The duplicate check mostly catches contacts added by hand or through integrations, and same-name-and-company matches.
- **The suggested main record is a hint, not a decision.** Deals count first, then notes, meetings and tasks together, then the latest activity. Records with equal history get no mark.
- **Only meetings and tasks linked to the deal itself count as its next action.** One that is linked only to the contact is not seen. Overdue tasks and tasks without a due date don't count either.
- **The deactivated-owner check includes closed deals.** Reassigning a closed deal changes who it is credited to in HubSpot reports, so decide case by case.
- **HubSpot fills in lifecycle stage automatically** (usually *Lead*), so the empty-lifecycle check will usually report 0 in HubSpot.
- **Stage entry dates start when a deal enters its stage** (or when it was imported). Freshly imported deals are never stale. Deals without a stage date are skipped and counted in the report.
- **GitHub may delay scheduled runs** at busy times, and disables scheduled workflows in a public repo after 60 days without repository activity.
- Built and tested on HubSpot's free tier; very large portals will be slow, because every record is read on each run.

## How to run

### 1. Create a HubSpot Private App

1. In HubSpot, open **Settings → Integrations → Private Apps** (in newer portals: **Development → Legacy apps**) and create an app.
2. On the **Scopes** tab, select only `crm.objects.contacts.read`, `crm.objects.companies.read`, `crm.objects.deals.read` and `crm.objects.owners.read`.
3. Create the app and copy its access token.

If you set the app up before the deactivated-owner check existed, add `crm.objects.companies.read` to it; without that scope the run stops with a clear 403 error.

### 2. Create a Telegram bot and find the chat ID

1. In Telegram, message [@BotFather](https://t.me/BotFather), send `/newbot` and copy the token.
2. Open a chat with your new bot and send it any message (or add the bot to a private group).
3. Open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy `chat.id` from the response. Don't share that URL: it contains the token.

### 3. Install

```bash
git clone https://github.com/Bohdan19999/hubspot-crm-hygiene-bot.git
cd hubspot-crm-hygiene-bot
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

### 4. Configure

Copy `.env.example` to `.env` and fill in `HUBSPOT_TOKEN`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Optionally set `REPORT_LANG=uk` for a Ukrainian report and `HUBSPOT_PORTAL_ID` for record links in the CSV. Add `OWNER_ROUTES` to send each owner their own list (see [Personal report for each owner](#personal-report-for-each-owner)). Never commit `.env`.

### 5. Run locally

```bash
pytest                                                  # tests use mocks, no real API calls
python -m crm_hygiene run --stale-days 30 --dry-run     # print the report, send nothing
python -m crm_hygiene run --lang uk --dry-run           # the same report in Ukrainian
python -m crm_hygiene run --no-csv                      # send the report without the CSV
python -m crm_hygiene run --stale-days 30               # send the report to Telegram
```

### 6. Run every week on GitHub Actions

1. In your GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret** and add `HUBSPOT_TOKEN`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Add `OWNER_ROUTES` too if owners should get personal reports.
2. Open **Actions → Weekly CRM audit → Run workflow** to test it once by hand.
3. After that, it runs every Monday at 07:00 UTC ([weekly-audit.yml](.github/workflows/weekly-audit.yml)). [tests.yml](.github/workflows/tests.yml) runs `ruff` and `pytest` on every push.

### Optional: test data

`scripts/make_test_data.py` writes fictional `data/contacts.csv` and `data/deals.csv` with deliberate problems, ready for HubSpot's import tool. `scripts/fetch_preview.py` and `scripts/run_checks.py` print what the bot reads and finds, with emails masked.

## Key decisions

- **Read-only by design:** read scopes only, and only `GET` and `batch/read` requests, so the bot cannot change CRM data.
- **Few API calls:** history is fetched only for contacts in a duplicate group, and meetings and tasks only for stale deals. Both use batch endpoints (up to 1,000 records per associations call, 100 per objects call). On a rate limit (`429`) the client waits as long as HubSpot asks and retries.
- **CRM-agnostic core:** checks run on internal `Contact`, `Company` and `Deal` models. HubSpot is one connector in `connectors/`, so another CRM can be added without changing the checks or the report.
- **Checks are pure functions:** each takes a list of models and returns issues. No I/O, so they are easy to unit-test.
- **Stage age from "date entered stage", not "last modified":** `hs_lastmodifieddate` changes on any edit, so a deal that was touched but never moved would look fresh.
- **Config only through environment variables:** `.env` locally, repository secrets in CI.
- **Telegram for delivery:** free, a push notification on the phone, and a single HTTP call with no SDK.
- **Few dependencies:** `httpx` and `python-dotenv` at runtime, with no HubSpot SDK.

## Stack

- Python 3.11+
- `httpx` for the HubSpot CRM v3 API and the Telegram Bot API
- `python-dotenv` for configuration
- `pytest` and `respx` for tests (HTTP is mocked, so tests never call a real portal or bot)
- `ruff` for linting
- GitHub Actions for tests and the weekly schedule

## Project layout

```
src/crm_hygiene/
  __main__.py            # python -m crm_hygiene
  cli.py                 # "run" command: fetch, check, report, send
  config.py              # settings from the environment / .env
  models.py              # Contact, Company, Deal, Owner, …: CRM-agnostic dataclasses
  audit.py               # fetches the data the checks need and runs them
  checks.py              # seven pure hygiene checks and run_all_checks
  report.py              # Telegram report layout, split into messages of at most 4000 characters
  i18n.py                # report texts and plural rules: uk and en
  csv_export.py          # full list of issues as CSV (no emails, formula-safe)
  owner_reports.py       # split issues by owner and build each owner's personal report
  telegram_notifier.py   # Telegram Bot API sendMessage and sendDocument
  connectors/
    hubspot_client.py    # read-only HubSpot client and mapping to models
scripts/                 # test data generator and console previews
examples/                # owner_routes.example.json (made-up data)
tests/
.github/workflows/       # weekly audit and tests
docs/PLAN.md
```

## License

MIT
