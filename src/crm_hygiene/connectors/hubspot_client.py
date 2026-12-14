"""Read-only HubSpot CRM v3 connector.

Only GET requests are made; there is no code path that creates, updates or deletes
anything. The token lives only in the Authorization header of the HTTP session and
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
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Self

import httpx

from crm_hygiene.models import Contact, Deal, Owner

log = logging.getLogger(__name__)

BASE_URL = "https://api.hubapi.com"
PAGE_SIZE = 100

CONTACT_PROPERTIES = [
    "firstname", "lastname", "email", "company", "lifecyclestage", "hubspot_owner_id",
]
DEAL_PROPERTIES = ["dealname", "amount", "dealstage", "pipeline", "hubspot_owner_id"]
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

    def get_deals(self) -> list[Deal]:
        stages, pipelines = self._get_deal_pipelines()
        date_props = [p + sid for sid in stages for p in STAGE_DATE_PREFIXES]
        params = {"properties": ",".join(DEAL_PROPERTIES + date_props), "archived": "false"}
        return [
            _to_deal(r, stages, pipelines)
            for r in self._paginate("/crm/v3/objects/deals", params)
        ]

    # ---- internals --------------------------------------------------------------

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
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.get(path, params=params)
            except httpx.HTTPError as exc:
                # Message only: never chain the request object (it carries the header).
                raise HubSpotError(f"Network error calling HubSpot {path}: "
                                   f"{type(exc).__name__}") from None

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
                    "read scopes crm.objects.contacts.read, crm.objects.deals.read and "
                    f"crm.objects.owners.read. HubSpot says: {_api_message(resp)}"
                )
            if resp.is_error:
                raise HubSpotError(
                    f"HubSpot {path} failed with {resp.status_code}: {_api_message(resp)}"
                )
            return resp.json()
        raise HubSpotError(f"HubSpot {path}: still rate-limited after "
                           f"{self._max_retries} retries")


# ---- helpers ------------------------------------------------------------------


def _retry_after(resp: httpx.Response, attempt: int) -> float:
    try:
        return max(float(resp.headers["Retry-After"]), 0.5)
    except (KeyError, ValueError):
        return min(2.0 ** attempt, 30.0)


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
