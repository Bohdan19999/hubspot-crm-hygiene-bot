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
class Owner:
    id: str
    name: str
    email: str | None
