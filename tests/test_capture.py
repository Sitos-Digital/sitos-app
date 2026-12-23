from __future__ import annotations

import pytest

pytestmark = pytest.mark.anyio

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from tests.helpers import capture_payload, event_payload


async def test_duplicate_submission_reuses_lead_and_snapshot(client, repository, settings):
    key = str(uuid4())
    original = capture_payload(settings)
    first = await client.post("/v1/captures", headers={"Idempotency-Key": key}, json=original)

    assert first.status_code == 201
    assert first.json()["code"] == "CAPTURE_CREATED"
    assert first.json()["deduplicated"] is False

    retry = capture_payload(
        settings,
        visit_id=original["visit_id"],
        occurred_at=(datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
    )
    second = await client.post("/v1/captures", headers={"Idempotency-Key": key}, json=retry)

    assert second.status_code == 200
    assert second.json()["code"] == "CAPTURE_DUPLICATE"
    assert second.json()["deduplicated"] is True
    assert second.json()["lead_id"] == first.json()["lead_id"]
    assert second.json()["benefit_url"] == first.json()["benefit_url"]
    assert len(repository.leads) == 1
    assert len([event for event in repository.events if event["tipo"] == "lead_created"]) == 1
    assert len([event for event in repository.events if event["tipo"] == "benefit_delivered"]) == 1
    assert len(repository.notifications) == 1


async def test_deduplication_by_email_with_new_key(client, repository, settings):
    first = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(settings, contato="ana@example.com"),
    )
    second = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(settings, contato="ANA@EXAMPLE.COM", nome="Ana Maria"),
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["code"] == "CAPTURE_DUPLICATE"
    assert len(repository.leads) == 1
    assert len(repository.consent_logs) == 1
    assert len([event for event in repository.events if event["tipo"] == "lead_created"]) == 1
    assert len([event for event in repository.events if event["tipo"] == "benefit_delivered"]) == 2


async def test_invalid_fields_are_rejected_without_persisting(client, repository, settings):
    cases = [
        capture_payload(settings, nome="A\u0007B"),
        capture_payload(settings, contato="123456"),
        capture_payload(settings, attribution={"utm_medium": "paid"}),
        capture_payload(settings, attribution={"utm_campaign": "Campanha Com Espacos"}),
    ]
    for payload in cases:
        response = await client.post(
            "/v1/captures",
            headers={"Idempotency-Key": str(uuid4())},
            json=payload,
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"

    assert repository.leads == {}
    assert repository.events == []
    assert repository.notifications == []


async def test_missing_consent_is_rejected(client, repository, settings):
    response = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(settings, consent={"accepted": False}),
    )

    assert response.status_code == 422
    assert "consent.accepted" in response.json()["field_errors"]
    assert repository.leads == {}
    assert repository.events == []


async def test_idempotency_key_reuse_with_different_payload(client, settings):
    key = str(uuid4())
    first = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": key},
        json=capture_payload(settings, contato="ana@example.com"),
    )
    second = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": key},
        json=capture_payload(settings, contato="outro@example.com"),
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["code"] == "IDEMPOTENCY_KEY_REUSE"


async def test_attribution_parameters_are_persisted(client, repository, settings):
    response = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(
            settings,
            contato="bruno@example.com",
            attribution={
                "utm_source": "INSTAGRAM",
                "utm_medium": "ORGANIC",
                "utm_campaign": "campanha-outubro",
                "utm_content": "Variante-A",
            },
        ),
    )

    assert response.status_code == 201
    assert repository.events
    expected = {
        "utm_source": "instagram",
        "utm_medium": "organic",
        "utm_campaign": "campanha-outubro",
        "utm_content": "variante-a",
    }
    for event in repository.events:
        assert all(event[field] == value for field, value in expected.items())
        assert event["propriedades"]["raw_attribution"] == expected
        assert event["campaign_id"] == repository.campaign_id
        assert event["post_id"] is None


async def test_unknown_campaign_keeps_raw_attribution(client, repository, settings):
    response = await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(
            settings,
            contato="carla@example.com",
            attribution={"utm_campaign": "desconhecida"},
        ),
    )

    assert response.status_code == 201
    assert repository.events
    assert all(event["campaign_id"] is None for event in repository.events)
    assert all(
        event["propriedades"]["raw_attribution"] == {"utm_campaign": "desconhecida"}
        for event in repository.events
    )


async def test_public_config_uses_explicit_configuration(client):
    response = await client.get("/v1/public/config")

    assert response.status_code == 200
    body = response.json()
    assert body["allowed_params"] == [
        "utm_source", "utm_medium", "utm_campaign", "utm_content"
    ]
    assert body["allowed_mediums"] == ["organic"]
    assert body["service_types"][0]["x_days"] is None
    assert body["service_types"][0]["r_days"] == 5
    assert body["benefit"]["url"] == "/beneficios/planilha-gastos-v1.csv"


async def test_event_endpoints_deduplicate_form_start(client, repository, settings):
    visit_id = str(uuid4())
    view = await client.post(
        "/v1/events",
        headers={"Idempotency-Key": str(uuid4())},
        json=event_payload(settings, visit_id=visit_id),
    )
    form = await client.post(
        "/v1/events",
        headers={"Idempotency-Key": str(uuid4())},
        json=event_payload(settings, tipo="form_start", visit_id=visit_id),
    )
    duplicate = await client.post(
        "/v1/events",
        headers={"Idempotency-Key": str(uuid4())},
        json=event_payload(settings, tipo="form_start", visit_id=visit_id),
    )

    assert view.status_code == 201
    assert form.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.json()["code"] == "EVENT_DUPLICATE"
    assert len(repository.events) == 2


async def test_missing_idempotency_key_is_rejected(client, settings):
    response = await client.post("/v1/captures", json=capture_payload(settings))
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_IDEMPOTENCY_KEY"
