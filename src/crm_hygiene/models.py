"""CRM-agnostic domain models.

Connectors map their API responses into these classes; checks and reports only
ever see these. Nothing here knows about HubSpot.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Contact:
    id: str
    first_name: str | None
    last_name: str | None
    email: str | None
    company: str | None
    lifecycle_stage: str | None
    owner_id: str | None
    last_activity_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ContactHistory:
    """How much CRM history hangs on one contact; used to compare duplicates."""

    deals: int = 0
    notes: int = 0
    meetings: int = 0
    tasks: int = 0
    last_activity_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Deal:
    id: str
    name: str | None
    amount: Decimal | None
    stage: str | None
    pipeline: str | None
    stage_entered_at: datetime | None  # timezone-aware (UTC); None if the CRM doesn't say
    owner_id: str | None


@dataclass(frozen=True, slots=True)
class Activity:
    """A meeting or task linked to a deal."""

    at: datetime | None  # meeting start or task due date
    is_open: bool  # False once completed, cancelled, ...


@dataclass(frozen=True, slots=True)
class Company:
    id: str
    name: str | None
    owner_id: str | None


@dataclass(frozen=True, slots=True)
class Owner:
    id: str
    name: str
    email: str | None
