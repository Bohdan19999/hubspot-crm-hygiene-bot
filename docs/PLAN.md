# 7-day MVP plan

**MVP goal:** one command that reads a real HubSpot free-tier portal, runs four read-only checks and posts a report to Telegram, on a weekly schedule.

**Out of scope for the MVP:** any write to the CRM, a web UI, other CRMs (the structure allows them, but none is built yet), and history across runs.

---

## Day 1: Foundations and config

- Set up a virtual environment and install the package in editable mode with dev extras.
- `config.py`: a `Settings` dataclass loaded from the environment, failing fast with a clear error when a required variable is missing. Defaults: `STALE_DEAL_DAYS=30`, `LOG_LEVEL=INFO`.
- Create the HubSpot Private App with only these scopes: `crm.objects.contacts.read`, `crm.objects.deals.read`, `crm.objects.owners.read`.
- Seed the test portal by hand with sample data: a few duplicates, ownerless contacts, contacts with blank fields and old deals.
- **Done when:** `Settings` loads from `.env`, and tests cover a missing variable and the defaults.

## Day 2: Domain models

- `models.py`: frozen dataclasses `Contact`, `Deal`, `Owner`, plus a `Finding` with a check name, severity, record ID, a human-readable message and an optional URL.
- Fields hold only what the checks need: `Contact(id, email, company, lifecycle_stage, owner_id, created_at)` and `Deal(id, name, pipeline, stage, stage_entered_at, owner_id, amount)`.
- No HubSpot names in these models.
- **Done when:** models are typed, and tests build them from fixtures.

## Day 3: HubSpot connector (read-only)

- `connectors/hubspot_client.py`: a thin `httpx` client for CRM v3 with paging (`after` cursor), and on `429` it waits for `Retry-After`.
- Read contacts with `email, company, lifecyclestage, hubspot_owner_id, hs_additional_emails`.
- Read deals with `dealname, dealstage, pipeline, hubspot_owner_id, amount`. Get the stage entry date from `propertiesWithHistory=dealstage`, or from the `hs_v2_date_entered_<stage>` properties. Confirm which one works on the free tier.
- Read owners from `/crm/v3/owners` to resolve owner names.
- Map API responses to the internal models. Expose only `fetch_*` methods, so the client has no write path.
- **Done when:** respx-mocked tests cover paging, 429 handling and mapping, and one manual run against the test portal prints the record counts.

## Day 4: Checks

- `checks.py`: four pure functions, each taking a list of models and returning a `list[Finding]`:
  - `find_duplicate_emails`: normalize emails (trim, lower-case) and include additional emails. HubSpot already blocks exact duplicates of the primary email, so the real duplicates hide in case and whitespace variants and in secondary emails.
  - `find_contacts_without_owner`
  - `find_contacts_missing_fields`: email, company, lifecycle stage. A record missing several fields gives one finding that lists all of them.
  - `find_stuck_deals(deals, days, now)`: inject `now` so tests are deterministic. Skip closed-won and closed-lost stages.
- **Done when:** each check has tests for edge cases: empty input, `None` and whitespace values, and deals right on the day threshold.

## Day 5: Report and Telegram

- `report.py`: group findings by check and show counts plus the top N examples per check, with links to records. Keep the message under Telegram's 4096-character limit and add "…and N more" when trimmed.
- `telegram_notifier.py`: `sendMessage` with HTML parse mode, escaping record names, with retry on network errors. Log errors without ever logging the token.
- **Done when:** a snapshot test of the report text passes, a mocked Telegram call passes, and one real message arrives in the test chat.

## Day 6: CLI and end-to-end run

- Add `cli.py` and a `crm-hygiene` entry point in `pyproject.toml`.
- Flags: `--dry-run` prints the report to stdout instead of sending it, and `--stale-days` overrides the env value.
- Wire it together: config, connector, checks, report, notifier. Exit code 0 on success and non-zero on API or config errors.
- **Done when:** `crm-hygiene --dry-run` and a real send both work against the test portal.

## Day 7: Schedule, polish and publish

- GitHub Actions workflow: a weekly cron plus `workflow_dispatch`. Tokens come from repository secrets. CI runs `ruff` and `pytest` on every push.
- README: real setup steps, a screenshot of a sample Telegram report and a "How to add another CRM connector" section.
- Final check that no secrets are in the repo or its git history, that `.env` is ignored, and that the token's scopes are read-only.
- **Done when:** the scheduled workflow runs green once, and the repo is ready to make public.

---

## Risks and open questions

- **Stage entry date on the free tier:** confirm on Day 3 which source is available. If neither is, fall back to `hs_lastmodifieddate` and label the check "no activity" rather than "stuck in stage".
- **Rate limits:** the free tier allows about 100 requests per 10 seconds for Private Apps. That is fine for a small portal, but the 429 handling must work.
- **Personal data in reports:** Telegram messages will contain names and emails. Send only to a private chat, and consider masking emails as an option.
