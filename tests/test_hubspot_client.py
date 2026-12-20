from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
import respx

from crm_hygiene.connectors.hubspot_client import (
    BASE_URL,
    HubSpotAuthError,
    HubSpotClient,
    HubSpotPermissionError,
)
from crm_hygiene.models import Contact

TOKEN = "pat-test-secret-token"


@pytest.fixture
def client():
    with HubSpotClient(TOKEN, sleep=lambda _s: None) as c:
        yield c


def _contact(id_, email):
    return {
        "id": id_,
        "properties": {
            "firstname": "Test",
            "lastname": id_,
            "email": email,
            "company": " ",
            "lifecyclestage": "lead",
            "hubspot_owner_id": None,
        },
    }


@respx.mock
def test_get_contacts_follows_pagination(client):
    route = respx.get(f"{BASE_URL}/crm/v3/objects/contacts").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "results": [_contact("1", "a@x.com"), _contact("2", "b@x.com")],
                    "paging": {"next": {"after": "2"}},
                },
            ),
            httpx.Response(200, json={"results": [_contact("3", None)]}),
        ]
    )

    contacts = client.get_contacts()

    assert [c.id for c in contacts] == ["1", "2", "3"]
    assert route.call_count == 2
    first, second = (call.request.url.params for call in route.calls)
    assert first["limit"] == "100" and "after" not in first
    assert second["after"] == "2"
    assert contacts[0] == Contact(
        id="1",
        first_name="Test",
        last_name="1",
        email="a@x.com",
        company=None,
        lifecycle_stage="lead",
        owner_id=None,
    )
    assert contacts[2].email is None
    assert all(call.request.method == "GET" for call in route.calls)


@respx.mock
def test_401_raises_auth_error_without_leaking_token(client):
    respx.get(f"{BASE_URL}/crm/v3/objects/contacts").mock(
        return_value=httpx.Response(401, json={"message": "Authentication credentials not found"})
    )

    with pytest.raises(HubSpotAuthError) as exc_info:
        client.get_contacts()

    assert "401" in str(exc_info.value)
    assert "HUBSPOT_TOKEN" in str(exc_info.value)
    assert TOKEN not in str(exc_info.value)
    assert TOKEN not in repr(client)
    assert exc_info.value.__cause__ is None


@respx.mock
def test_403_raises_permission_error(client):
    respx.get(f"{BASE_URL}/crm/v3/owners").mock(
        return_value=httpx.Response(403, json={"message": "missing scopes"})
    )
    with pytest.raises(HubSpotPermissionError, match="crm.objects.owners.read"):
        client.get_owners()


@respx.mock
def test_429_is_retried_after_pause():
    pauses = []
    respx.get(f"{BASE_URL}/crm/v3/owners").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(
                200,
                json={
                    "results": [
                        {"id": "7", "firstName": "Ann", "lastName": "Lee", "email": "ann@x.com"}
                    ]
                },
            ),
        ]
    )
    with HubSpotClient(TOKEN, sleep=pauses.append) as c:
        owners = c.get_owners()

    assert pauses == [2.0]
    assert owners[0].name == "Ann Lee"


@respx.mock
def test_get_deals_maps_stage_labels_and_entry_date(client):
    respx.get(f"{BASE_URL}/crm/v3/pipelines/deals").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "default",
                        "label": "Sales Pipeline",
                        "stages": [{"id": "qualifiedtobuy", "label": "Qualified To Buy"}],
                    }
                ]
            },
        )
    )
    deals_route = respx.get(f"{BASE_URL}/crm/v3/objects/deals").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "9",
                        "properties": {
                            "dealname": "Pilot",
                            "amount": "1500.50",
                            "dealstage": "qualifiedtobuy",
                            "pipeline": "default",
                            "hubspot_owner_id": "7",
                            "hs_v2_date_entered_qualifiedtobuy": "2026-11-01T09:30:00.000Z",
                        },
                    }
                ]
            },
        )
    )

    [deal] = client.get_deals()

    requested = deals_route.calls[0].request.url.params["properties"].split(",")
    assert "hs_v2_date_entered_qualifiedtobuy" in requested
    assert deal.stage == "Qualified To Buy"
    assert deal.pipeline == "Sales Pipeline"
    assert deal.amount == Decimal("1500.50")
    assert deal.stage_entered_at == datetime(2026, 11, 1, 9, 30, tzinfo=UTC)
