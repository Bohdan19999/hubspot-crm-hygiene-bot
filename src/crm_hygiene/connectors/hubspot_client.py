"""Read-only HubSpot CRM v3 connector.

Nothing is ever created, updated or deleted. Requests are GET, plus POST to HubSpot's
``.../batch/read`` endpoints: those only read, the IDs just travel in the body. The client
refuses to POST anywhere else. The token lives only in the Authorization header of the HTTP session and
never appears in logs, reprs or error messages.

Stage entry date
----------------
HubSpot keeps one "date entered <stage>" property per pipeline stage
(``hs_v2_date_entered_<stage_id>``, older portals also ``hs_date_entered_<stage_id>``).
We read the deal pipelines once to learn the stage IDs, request those properties and
take the one for the deal's current stage. ``hs_lastmodifieddate`` is not used: it
changes on any edit (amount, note, owner), so a deal that was touched but never moved
would look fresh.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Self

import httpx

from crm_hygiene.models import Activity, Company, Contact, ContactHistory, Deal, Owner

log = logging.getLogger(__name__)

BASE_URL = "https://api.hubapi.com"
PAGE_SIZE = 100  # also the limit per objects batch/read call
ASSOCIATION_BATCH_SIZE = 1000  # HubSpot's limit per associations batch/read call

CONTACT_PROPERTIES = [
    "firstname",
    "lastname",
    "email",
    "company",
    "lifecyclestage",
    "hubspot_owner_id",
    "notes_last_updated",  # HubSpot's "Last activity date"
]
COMPANY_PROPERTIES = ["name", "hubspot_owner_id"]
DEAL_PROPERTIES = ["dealname", "amount", "dealstage", "pipeline", "hubspot_owner_id"]
MEETING_PROPERTIES = ["hs_meeting_start_time", "hs_timestamp", "hs_meeting_outcome"]
TASK_PROPERTIES = ["hs_timestamp", "hs_task_status"]  # hs_timestamp is the due date
FINISHED_MEETING_OUTCOMES = frozenset({"COMPLETED", "CANCELED", "NO_SHOW", "RESCHEDULED"})
STAGE_DATE_PREFIXES = ("hs_v2_date_entered_", "hs_date_entered_")


class HubSpotError(RuntimeError):
    """A HubSpot API call failed."""


class HubSpotAuthError(HubSpotError):
    """401: the token is missing, wrong, revoked or expired."""


class HubSpotPermissionError(HubSpotError):
    """403: the token is valid but lacks a required scope."""


class HubSpotClient:
    def __init__(
        self,
        token: str,
        *,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not token:
            raise ValueError("HubSpot token is empty")
        self._http = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        self._max_retries = max_retries
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"HubSpotClient(base_url={str(self._http.base_url)!r})"

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- public API -------------------------------------------------------------

    def get_contacts(self) -> list[Contact]:
        params = {"properties": ",".join(CONTACT_PROPERTIES), "archived": "false"}
        return [_to_contact(r) for r in self._paginate("/crm/v3/objects/contacts", params)]

    def get_owners(self) -> list[Owner]:
        return [_to_owner(r) for r in self._paginate("/crm/v3/owners", {"archived": "false"})]

    def get_deactivated_owners(self) -> list[Owner]:
        """Owners whose HubSpot user was deactivated or removed ("archived" in the API)."""
        return [_to_owner(r) for r in self._paginate("/crm/v3/owners", {"archived": "true"})]

    def get_companies(self) -> list[Company]:
        params = {"properties": ",".join(COMPANY_PROPERTIES), "archived": "false"}
        return [_to_company(r) for r in self._paginate("/crm/v3/objects/companies", params)]

    def get_deals(self) -> list[Deal]:
        stages, pipelines = self._get_deal_pipelines()
        date_props = [p + sid for sid in stages for p in STAGE_DATE_PREFIXES]
        params = {"properties": ",".join(DEAL_PROPERTIES + date_props), "archived": "false"}
        return [
            _to_deal(r, stages, pipelines) for r in self._paginate("/crm/v3/objects/deals", params)
        ]

    def get_contact_histories(self, contacts: Sequence[Contact]) -> dict[str, ContactHistory]:
        """Number of deals, notes, meetings and tasks per contact, keyed by contact ID."""
        ids = [c.id for c in contacts]
        linked = {
            kind: self._get_associations("contacts", kind, ids)
            for kind in ("deals", "notes", "meetings", "tasks")
        }
        return {
            c.id: ContactHistory(
                **{kind: len(found.get(c.id, ())) for kind, found in linked.items()},
                last_activity_at=c.last_activity_at,
            )
            for c in contacts
        }

    def get_deal_activities(self, deal_ids: Sequence[str]) -> dict[str, list[Activity]]:
        """Meetings and tasks of each deal, keyed by deal ID (every ID is present)."""
        activities: dict[str, list[Activity]] = {i: [] for i in deal_ids}
        for kind, properties, to_activity in (
            ("meetings", MEETING_PROPERTIES, _meeting_to_activity),
            ("tasks", TASK_PROPERTIES, _task_to_activity),
        ):
            linked = self._get_associations("deals", kind, deal_ids)
            ids = dict.fromkeys(i for targets in linked.values() for i in targets)
            found = {
                str(raw["id"]): to_activity(raw.get("properties") or {})
                for raw in self._read_objects(kind, list(ids), properties)
            }
            for deal_id, targets in linked.items():
                activities[deal_id] += [found[i] for i in targets if i in found]
        return activities

    # ---- internals --------------------------------------------------------------

    def _read_objects(
        self, object_type: str, ids: Sequence[str], properties: list[str]
    ) -> Iterator[dict[str, Any]]:
        for start in range(0, len(ids), PAGE_SIZE):
            inputs = [{"id": i} for i in ids[start : start + PAGE_SIZE]]
            yield from self._batch_read(
                f"/crm/v3/objects/{object_type}/batch/read",
                {"properties": properties, "inputs": inputs},
            )

    def _get_associations(
        self, from_type: str, to_type: str, ids: Iterable[str]
    ) -> dict[str, list[str]]:
        """Return {from_id: [to_id, ...]}; records without associations are left out."""
        path = f"/crm/v4/associations/{from_type}/{to_type}/batch/read"
        found: dict[str, dict[str, None]] = {}  # inner dict: an ordered set
        pending = [{"id": i} for i in ids]
        while pending:
            batch, pending = (
                pending[:ASSOCIATION_BATCH_SIZE],
                pending[ASSOCIATION_BATCH_SIZE:],
            )
            for row in self._batch_read(path, {"inputs": batch}):
                from_id = str(row["from"]["id"])
                targets = found.setdefault(from_id, {})
                targets.update((str(to["toObjectId"]), None) for to in row.get("to", []))
                after = ((row.get("paging") or {}).get("next") or {}).get("after")
                if after:  # this record has more associations than fit in one response
                    pending.append({"id": from_id, "after": after})
        return {from_id: list(targets) for from_id, targets in found.items()}

    def _batch_read(self, path: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        if not path.endswith("/batch/read"):
            raise ValueError(f"Refusing to POST to {path}: this client is read-only")
        data = self._request("POST", path, json=body)
        for error in data.get("errors") or []:
            # 207: a record without associations, or one deleted during the run.
            if error.get("category") != "OBJECT_NOT_FOUND":
                message = str(error.get("message", "no details"))[:300]
                raise HubSpotError(f"HubSpot {path} failed for some records: {message}")
        return data.get("results", [])

    def _get_deal_pipelines(self) -> tuple[dict[str, str], dict[str, str]]:
        """Return ({stage_id: stage_label}, {pipeline_id: pipeline_label})."""
        data = self._get("/crm/v3/pipelines/deals")
        stages: dict[str, str] = {}
        pipelines: dict[str, str] = {}
        for p in data.get("results", []):
            pipelines[p["id"]] = p.get("label") or p["id"]
            for s in p.get("stages", []):
                stages[s["id"]] = s.get("label") or s["id"]
        return stages, pipelines

    def _paginate(self, path: str, params: dict[str, str]) -> Iterator[dict[str, Any]]:
        after: str | None = None
        while True:
            page_params = {**params, "limit": str(PAGE_SIZE)}
            if after:
                page_params["after"] = after
            data = self._get(path, page_params)
            yield from data.get("results", [])
            after = (data.get("paging") or {}).get("next", {}).get("after")
            if not after:
                return

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        return self._request("GET", path, params=params)

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                # Message only: never chain the request object (it carries the header).
                raise HubSpotError(
                    f"Network error calling HubSpot {path}: {type(exc).__name__}"
                ) from None

            if resp.status_code == 429 and attempt < self._max_retries:
                delay = _retry_after(resp, attempt)
                log.warning("HubSpot rate limit on %s, retrying in %.1fs", path, delay)
                self._sleep(delay)
                continue
            if resp.status_code == 401:
                raise HubSpotAuthError(
                    "HubSpot rejected the token (401). Check HUBSPOT_TOKEN in .env: "
                    "it may be wrong, revoked or rotated."
                )
            if resp.status_code == 403:
                raise HubSpotPermissionError(
                    f"HubSpot denied access to {path} (403). The Private App needs the "
                    "read scopes crm.objects.contacts.read, crm.objects.companies.read, "
                    f"crm.objects.deals.read and crm.objects.owners.read. HubSpot says: {_api_message(resp)}"
                )
            if resp.is_error:
                raise HubSpotError(
                    f"HubSpot {path} failed with {resp.status_code}: {_api_message(resp)}"
                )
            return resp.json()
        raise HubSpotError(f"HubSpot {path}: still rate-limited after {self._max_retries} retries")


# ---- helpers ------------------------------------------------------------------


def _retry_after(resp: httpx.Response, attempt: int) -> float:
    try:
        return max(float(resp.headers["Retry-After"]), 0.5)
    except (KeyError, ValueError):
        return min(2.0**attempt, 30.0)


def _api_message(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("message", "no details"))[:300]
    except ValueError:
        return "no details"


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_datetime(value: Any) -> datetime | None:
    text = _clean(value)
    if text is None:
        return None
    if text.isdigit():  # epoch milliseconds
        return datetime.fromtimestamp(int(text) / 1000, tz=UTC)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_amount(value: Any) -> Decimal | None:
    text = _clean(value)
    if text is None:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _to_contact(raw: dict[str, Any]) -> Contact:
    p = raw.get("properties") or {}
    return Contact(
        id=str(raw["id"]),
        first_name=_clean(p.get("firstname")),
        last_name=_clean(p.get("lastname")),
        email=_clean(p.get("email")),
        company=_clean(p.get("company")),
        lifecycle_stage=_clean(p.get("lifecyclestage")),
        owner_id=_clean(p.get("hubspot_owner_id")),
        last_activity_at=_parse_datetime(p.get("notes_last_updated")),
    )


def _meeting_to_activity(p: dict[str, Any]) -> Activity:
    starts = _parse_datetime(p.get("hs_meeting_start_time")) or _parse_datetime(
        p.get("hs_timestamp")
    )
    outcome = (_clean(p.get("hs_meeting_outcome")) or "").upper()
    return Activity(at=starts, is_open=outcome not in FINISHED_MEETING_OUTCOMES)


def _task_to_activity(p: dict[str, Any]) -> Activity:
    status = (_clean(p.get("hs_task_status")) or "").upper()
    return Activity(at=_parse_datetime(p.get("hs_timestamp")), is_open=status != "COMPLETED")


def _to_company(raw: dict[str, Any]) -> Company:
    p = raw.get("properties") or {}
    return Company(
        id=str(raw["id"]),
        name=_clean(p.get("name")),
        owner_id=_clean(p.get("hubspot_owner_id")),
    )


def _to_owner(raw: dict[str, Any]) -> Owner:
    name = " ".join(x for x in (raw.get("firstName"), raw.get("lastName")) if x)
    email = _clean(raw.get("email"))
    return Owner(id=str(raw["id"]), name=name or email or str(raw["id"]), email=email)


def _to_deal(raw: dict[str, Any], stages: dict[str, str], pipelines: dict[str, str]) -> Deal:
    p = raw.get("properties") or {}
    stage_id = _clean(p.get("dealstage"))
    pipeline_id = _clean(p.get("pipeline"))
    entered = None
    if stage_id:
        for prefix in STAGE_DATE_PREFIXES:
            entered = _parse_datetime(p.get(prefix + stage_id))
            if entered:
                break
    return Deal(
        id=str(raw["id"]),
        name=_clean(p.get("dealname")),
        amount=_parse_amount(p.get("amount")),
        stage=stages.get(stage_id, stage_id) if stage_id else None,
        pipeline=pipelines.get(pipeline_id, pipeline_id) if pipeline_id else None,
        stage_entered_at=entered,
        owner_id=_clean(p.get("hubspot_owner_id")),
    )
