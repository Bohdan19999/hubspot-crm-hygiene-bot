# hubspot-crm-hygiene-bot

A read-only weekly audit of a HubSpot portal that posts a short CRM hygiene report to Telegram.

> **Status:** early development. See [docs/PLAN.md](docs/PLAN.md).

## Problem

CRM data decays quietly. Duplicate contacts, records with no owner, missing key fields and deals that have not moved in weeks all make pipeline reports and outreach worse. In small teams on HubSpot's free tier, nobody owns cleanup, and the problems surface only once a forecast is already wrong.

## Solution

A small Python CLI, run once a week (cron or GitHub Actions), that:

1. Reads contacts, deals and owners from HubSpot through a Private App token.
2. Runs hygiene checks:
   - **Duplicate contacts:** the same email after normalization (trimmed, lower-cased).
   - **Contacts without an owner.**
   - **Contacts with empty key fields:** email, company or lifecycle stage.
   - **Stuck deals:** in the same pipeline stage for more than `STALE_DEAL_DAYS` days.
3. Sends a summary with counts and the worst offenders to a Telegram chat.

**It never creates, edits or deletes anything in the CRM.** The token only has read scopes, and the client only makes `GET` and search requests.

## Key decisions

- **Read-only by design:** the Private App gets only `*.read` scopes, so the bot cannot write even if the code had a bug.
- **CRM-agnostic core:** checks run on internal `Contact` and `Deal` models. HubSpot is one connector in `connectors/`, so another CRM can be added without changing the checks or the report.
- **Checks are pure functions:** each takes a list of models and returns findings. No I/O, so they are easy to unit-test.
- **Config only through environment variables:** a `.env` file locally and repository secrets in CI. Secrets never go in code or in the repo.
- **Telegram for delivery:** free, a push notification on the phone, and a single HTTP call with no SDK.
- **Few dependencies:** `httpx` and `python-dotenv` at runtime, with no HubSpot SDK, to keep the connector small and easy to read.

## Stack

- Python 3.11+
- `httpx` for the HubSpot CRM v3 API and the Telegram Bot API
- `python-dotenv` for configuration
- `pytest` and `respx` for tests (HTTP is mocked, so tests never call a real portal)
- `ruff` for linting and formatting
- GitHub Actions for the weekly schedule (planned)

## Project layout

```
src/crm_hygiene/
  config.py              # load and validate settings from the environment
  models.py              # Contact, Deal, Owner, Finding: CRM-agnostic dataclasses
  checks.py              # pure hygiene checks: models in, findings out
  report.py              # findings to a Telegram-sized text summary
  telegram_notifier.py   # send the summary through the Telegram Bot API
  connectors/
    hubspot_client.py    # read-only HubSpot API client and mapping to models
tests/
docs/PLAN.md
```

## Setup

Coming in the MVP. You will copy `.env.example` to `.env`, fill in the values and run the CLI.

## License

MIT
