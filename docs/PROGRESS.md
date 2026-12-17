# Progress log

Status as of 18.12.2026: **the MVP works end to end.** The bot reads a real HubSpot free-tier portal and runs six hygiene checks. It sends a report to Telegram in English (default) or Ukrainian, with the full list of issues attached as a CSV file in the same language. GitHub Actions runs it every Monday. There are 130 tests and all pass.

The original plan is in [PLAN.md](PLAN.md). The order of work differed from it slightly (see [Plan vs. reality](#plan-vs-reality)).

---

## Timeline

| Date | Commit | What was done |
|---|---|---|
| 13.12 | `eda9048` | Repository created (LICENSE, .gitignore) |
| 14.12 | `cd4b5b3` | Project skeleton, README, `.env.example`, `pyproject.toml`, 7-day plan |
| 14.12 | `fa86ed0` | Fictional test data generator for HubSpot import |
| 14.12 | `32654b2` | `Pipeline` column added to generated deals |
| 14.12 | `ed34871` | Read-only HubSpot client, domain models, preview script, tests |
| 14.12 | `5877175` | Six CRM hygiene checks with tests |
| 14.12 | `f018c4c` | Telegram report, notifier and `python -m crm_hygiene run` CLI |
| 15.12 | `f3ddc2f` | Weekly audit and CI workflows; security docs in README |
| 17.12 | `c78ff45` | Proof tests for the duplicate and stale-deal checks |
| 17.12 | `ef65848` | English report language; all report texts moved to `i18n.py` |
| 17.12 | `1c920b2` | Full list of issues as a CSV attachment; `sendDocument` |
| 17.12 | `a3e2483` | `HUBSPOT_PORTAL_ID` passed to the weekly workflow |
| 18.12 | `f41d832` | English becomes the default report language; CSV `details` follow the report language; `REPORT_LANG: en` in the workflow (**not pushed yet**) |

---

## 1. Project setup

- `src/` layout with the package `crm_hygiene`, configured in `pyproject.toml` (hatchling).
- Runtime dependencies: `httpx` and `python-dotenv`. Dev dependencies: `pytest`, `respx` and `ruff`.
- Local virtual environment `.venv` (Python 3.14). The project supports Python 3.11+.
- `.env` holds secrets and is git-ignored. `.env.example` lists the variable names: `HUBSPOT_TOKEN`, `HUBSPOT_PORTAL_ID`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `STALE_DEAL_DAYS`, `OWNER_EMAIL`, `REPORT_LANG`, `LOG_LEVEL`.
- Git commits use the GitHub no-reply address. One early commit carried a personal email; it was rewritten and force-pushed, so the email is no longer in the branch history.

## 2. Test data and import into HubSpot

- [`scripts/make_test_data.py`](../scripts/make_test_data.py) writes `data/contacts.csv` (80 contacts) and `data/deals.csv` (25 deals). The `data/` folder is git-ignored.
- All people and companies are fictional. Email addresses use made-up company domains with a real `.com` TLD.
- Deliberate problems in the contacts:
  - 8 duplicate pairs (same email, different case and whitespace)
  - 10 contacts without an owner
  - 10 without a company
  - 8 without a lifecycle stage
  - 3 without an email
- Deals all use the `Sales Pipeline` and HubSpot's default stage names. 12 of them are in early stages.
- The contact owner comes from `OWNER_EMAIL` in `.env`.
- Output is the same on every run (seeded random).

**What HubSpot did on import:**

- **Merged the 8 duplicate pairs:** 80 rows became 72 contacts. With HubSpot's 2 sample contacts, the portal has 74.
- **Filled in an empty lifecycle stage** with `Lead`.
- **Set every deal's "date entered stage" to the import time.**

## 3. Reading from HubSpot (read-only)

- [`models.py`](../src/crm_hygiene/models.py): `Contact`, `Deal` and `Owner` dataclasses with no HubSpot dependency.
- [`connectors/hubspot_client.py`](../src/crm_hygiene/connectors/hubspot_client.py): `HubSpotClient` with `get_contacts()`, `get_deals()` and `get_owners()`.
  - **GET requests only.** There is no code path that writes to the CRM.
  - **Pagination** with `after`, 100 records per page.
  - **Rate limits:** on 429 it waits for `Retry-After` and retries, up to 5 times.
  - **Clear errors on 401 and 403.** They name what to check: the token in `.env` and the app's scopes.
  - **The token never appears** in reprs, error messages or exception chains.
- **Stage age** comes from `hs_v2_date_entered_<stage>`, falling back to `hs_date_entered_<stage>`. Stage IDs are read from `/crm/v3/pipelines/deals`, which also gives human-readable stage and pipeline names. `hs_lastmodifieddate` was rejected because any edit resets it.
- [`scripts/fetch_preview.py`](../scripts/fetch_preview.py) prints counts and examples, with emails masked (`a***@x.com`).

## 4. Hygiene checks

[`checks.py`](../src/crm_hygiene/checks.py) contains pure functions over the models. They do no I/O and never modify their input. Each check returns a list of `Issue` (check, severity, record ID, message, plus a record name and structured details for the report).

| Check | Severity | Logic |
|---|---|---|
| `possible_duplicates` | high | Same email after trim and case-folding, **or** same first name + last name + company (all three must be present). Matches chain into one group, and each group is one issue. |
| `contacts_missing_email` | high | Email empty or whitespace |
| `stale_deals` | high | Open deal (not Closed Won/Lost) in its current stage for **more than** N days (default 30). Deals without a stage date are skipped and counted separately. |
| `contacts_without_owner` | medium | No owner |
| `contacts_missing_lifecycle_stage` | medium | Lifecycle stage empty |
| `contacts_missing_company` | low | Company empty |

`run_all_checks(contacts, deals, stale_days)` returns the issues plus counts per check and per severity. Issue messages never contain email addresses.

## 5. Report, Telegram and CLI

- [`report.py`](../src/crm_hygiene/report.py), `build_report(result, stale_days, lang="uk")`, produces Telegram HTML (English since 17.12, see section 8):
  - a header with the date and «Перевірено N контактів і M угод»;
  - checks with problems first, ordered by severity (🔴 🟠 🟡), each with up to 3 examples (name and ID only);
  - one «✅ Без проблем: …» line for checks with zero issues;
  - a «Що робити» block with recommendations;
  - a short green report when nothing is wrong.

  Ukrainian plural forms are handled (1 контакт / 2 контакти / 5 контактів). All CRM values are HTML-escaped. Text over 4000 characters is cut at whole lines and gets a note.
- [`telegram_notifier.py`](../src/crm_hygiene/telegram_notifier.py), `send_message(text)`, uses Bot API `sendMessage`:
  - a 15-second timeout and a retry on 429;
  - clear errors for a wrong token, a wrong chat ID and a bot with no access to the chat.

  The bot token is part of the URL, so httpx request logging is capped at WARNING, errors are built from Telegram's description only, and the token is scrubbed from them.
- **CLI:** `python -m crm_hygiene run --stale-days 30 [--lang uk|en] [--no-csv] [--dry-run]`. With `--dry-run` it prints the report and sends nothing. Without it, the Telegram settings are checked first, before the slow fetch from HubSpot.
- **First real send:** 14.12.2026, 25 issues. Telegram accepted it.

## 6. Automation and security

- [`.github/workflows/weekly-audit.yml`](../.github/workflows/weekly-audit.yml) runs every Monday at 07:00 UTC and on manual dispatch:
  - Python 3.11, `pip install .`, then `python -m crm_hygiene run --stale-days 30`;
  - the three tokens and the optional `HUBSPOT_PORTAL_ID` come from GitHub Secrets; `REPORT_LANG: en` is set in the step;
  - `permissions: contents: read`, no persisted checkout credentials, a 10-minute timeout and a concurrency guard.
- [`.github/workflows/tests.yml`](../.github/workflows/tests.yml) runs `ruff` and `pytest` on every push, on Python 3.11 and 3.13.
- **Git history scan** covered all refs and the reflog (9 commits):
  - no `.env` file was ever committed;
  - no real HubSpot or Telegram tokens were found;
  - the exact token values from the local `.env` appear nowhere;
  - the only pattern matches are two obviously fake values in tests.
- The README has **Security and limitations** and **How to run** sections.

## 7. Proving the duplicate and stale-deal checks

On live data these checks showed «без проблем»: HubSpot had merged the duplicates, and the deals were only days old. Four tests on synthetic data now prove both checks:

- two contacts with the same email in different case and whitespace → found (reason: email);
- two contacts with the same name and company but different emails → found (reason: name + company);
- deals 45, 30 and 10 days in stage → only the 45-day deal is flagged, because the limit is strictly more than 30;
- all of the above through `run_all_checks` → 2 duplicate groups and 1 stale deal.

**Live check:** `--stale-days 1 --dry-run` on 17.12 flagged 16 open deals at «2 дні», so stage dates are read from HubSpot and used correctly.

## 8. English report

The report can now be in English or Ukrainian, for a portfolio aimed at an English-speaking audience. Since 18.12 (`f41d832`) English is the default:

- the footer reads «The bot only reads the CRM and never changes anything in it.»;
- the CSV caption and `details` column use the report language;
- a golden-snapshot test proves the Ukrainian report is unchanged character for character.

- **Choosing the language:** `REPORT_LANG=uk|en` in `.env`, or `--lang` for one run. The flag overrides `.env`, and an unknown language is rejected with a clear error.
- **[`i18n.py`](../src/crm_hygiene/i18n.py)** holds all report texts in both languages: the title, the «checked» line, check names, «No issues», «What to do», the truncation note, the read-only line and duplicate reasons. `report.py` keeps the one shared layout and logic, so nothing is duplicated.
- **Plural rules per language:** English 1 contact / 2 contacts; Ukrainian 1 контакт / 2 контакти / 5 контактів, unchanged. The date format is DD.MM.YYYY in both.
- **The Ukrainian report did not change:** all 55 earlier tests passed without editing their expectations.
- **32 new tests,** each run for both languages:
  - expected lines are present, there are no email addresses, HTML is escaped, and a zero-issue report is short and intact;
  - no unfilled placeholders and no Cyrillic in the English report;
  - both languages have the same set of keys;
  - `--lang` overrides `REPORT_LANG`.
- **README:** a «Report language» section with a real English example.

## 9. Full list of issues as CSV

The Telegram message shows at most three examples per check. Since 17.12 the full list is attached after it as a CSV file.

- [`csv_export.py`](../src/crm_hygiene/csv_export.py) writes the columns `check, severity, record_type, record_id, name, details, hubspot_url, group_id`.
- **Excel-friendly:** UTF-8 with BOM, so Cyrillic names display correctly.
- **Duplicates:** one row per contact in a group, sharing a `group_id` (`dup-1`, `dup-2`, …).
- **No emails or other contact details,** only ID, name and the problem.
- **Formula injection:** cells starting with `=`, `+`, `-`, `@`, tab or CR get a leading apostrophe.
- **`hubspot_url`:** built from the optional `HUBSPOT_PORTAL_ID` (`…/record/0-1/<id>` for contacts, `…/record/0-3/<id>` for deals). It is empty when the variable isn't set.
- **`send_document(path, caption)`:** a multipart `sendDocument` call. It shares the timeout, 429 retry and token protection with `send_message` through one `_post` method.
- **CLI:**
  - a normal run sends the report, then the CSV with a caption in the report's language;
  - the file lives in a temporary folder that is deleted right after sending;
  - `--dry-run` writes `./crm_audit.csv` (git-ignored) instead;
  - `--no-csv` turns the attachment off, and nothing is attached when there are no issues.
- **Tests:** 29 new ones, all mocked, covering the CSV format, duplicate groups, the absence of emails, formula escaping, a missing portal ID, `sendDocument` and the CLI paths. `tests/conftest.py` now isolates every test: it uses a temporary working folder and never reads the real `.env`.
- **Live dry-run:** 25 rows (12 without owner, 10 without company, 3 without email), 0 `@` characters, and record links filled in from `HUBSPOT_PORTAL_ID`.
- **Workflow:** commit `a3e2483` adds `HUBSPOT_PORTAL_ID: ${{ secrets.HUBSPOT_PORTAL_ID }}` to the audit step and changes nothing else. Without the secret, links in the CSV stay empty and the run still works.

## 10. Investigation: «the report didn't arrive» (18.12)

Read-only checks only; nothing was sent.

| Check | Result |
|---|---|
| Local bot token (`getMe`) | ✅ valid |
| Local chat ID (`getChat`) | ✅ reachable, a private chat |
| Webhook that could interfere | none |
| Last **Weekly CRM audit** run on GitHub | ✅ `success`, ran 17.12 09:36 UTC, including the send step |
| Runs after that | none |

**Likely causes:**

- **No run since 17.12:** pushes only trigger tests, and the next scheduled run is Monday 21.12 at 07:00 UTC.
- **The 17.12 report went to another chat:** if it isn't in the chat with the bot, the `TELEGRAM_CHAT_ID` secret on GitHub probably differs from the value in `.env`.

**Also noticed:** a remote branch `claude/project-thread-i1u6nm` that wasn't created in this session. It doesn't affect the schedule, which only runs on `main`.

## Plan vs. reality

[PLAN.md](PLAN.md) planned seven days: config, models, connector, checks, report and Telegram, CLI, then scheduling. All of it is done. The differences:

- **Test data came first.** Fictional CSVs were generated and imported into HubSpot before the connector was written, so it could be checked against a real portal immediately.
- **Configuration grew piece by piece** instead of one `Settings` class on day 1. Each feature added its own `load_*` function in `config.py`.
- **The plan's `Finding` model became `Issue`,** with severity, record name and structured details.
- **Extra work outside the plan:**
  - proof tests for duplicates and stale deals;
  - the English report;
  - the CSV attachment;
  - a git history scan for secrets.

---

## Current numbers on the test portal

| | |
|---|---|
| Contacts / deals / owners | 74 / 25 / 1 |
| Open deals | 16 (3 were closed after the first run) |
| Issues at `--stale-days 30` | 25: 3 without email, 12 without owner, 10 without company |
| Issues in the CSV (dry-run) | 25 rows |
| Tests | 130 passing |

## Known limitations

- **Exact-email duplicates can't exist in HubSpot,** because it blocks and merges them. On live data the duplicate check mainly catches same name + company.
- **HubSpot sets the lifecycle stage itself,** so that check is usually 0 there.
- **Stage dates can't be backdated.** Real stale deals only appear with time: the imported deals become stale around 13.01.2027.
- **Contact names are sent to Telegram,** in both the message and the CSV. Use a private chat.
- **CSV links point to `app.hubspot.com`.** EU portals (`app-eu1.hubspot.com`) would need a different base URL.
- **Scheduled GitHub runs can be delayed,** and they pause after 60 days without repository activity.

## Next steps

- [x] Add the three repository secrets on GitHub and run **Weekly CRM audit** by hand once (run on 17.12: `success`).
- [x] Confirm that the **Tests** workflow is green on Python 3.11 and 3.13 (every run so far: `success`).
- [ ] Check that the 17.12 report is in the chat with `@bohdan_crm_hygiene_bot`. If not, make the GitHub secret `TELEGRAM_CHAT_ID` match `.env`, then run **Weekly CRM audit** by hand.
- [x] Push commit `a3e2483` (pushed on 18.12).
- [ ] Add the `HUBSPOT_PORTAL_ID` secret on GitHub.
- [ ] Push commit `f41d832`: after that, the weekly report and CSV arrive in English.
- [ ] Find out where the remote branch `claude/project-thread-i1u6nm` came from.
- [ ] Commit this file (`docs/PROGRESS.md`).
- [ ] In HubSpot, add a manual duplicate pair (same name and company, different emails) and two clearly named open deals, then leave the deals' stages untouched.
- [ ] Check the Monday 18.01.2027 report: it should show the duplicate pair and the deals stale for more than 30 days.
- [ ] Optional: show lifecycle stage labels instead of internal values; flag owners who are no longer active; add a second CRM connector.
