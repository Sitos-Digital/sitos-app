from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from app.main import app, get_principal
from app.schemas import PrivacyEliminationIn
from tests.dashboard_data import principal
from tests.helpers import capture_payload

pytestmark = pytest.mark.anyio


@pytest.fixture
async def privacy_client(client, repository):
    privacy_user = repository.users["demo-privacidade"]

    async def privacy_principal():
        return principal("privacidade", privacy_user.id)

    app.dependency_overrides[get_principal] = privacy_principal
    yield client
    app.dependency_overrides.pop(get_principal, None)


async def _capture(client, settings, contact="ana@example.com", purposes=None):
    payload = capture_payload(
        settings,
        contato=contact,
        consent={"purposes": purposes or ["atendimento", "material_gastos", "contato_comercial"]},
    )
    response = await client.post(
        "/v1/captures", headers={"Idempotency-Key": str(uuid4())}, json=payload
    )
    assert response.status_code in {200, 201}, response.text
    return UUID(response.json()["lead_id"])


async def test_revocation_writes_revogado_em_and_blocks_future_purpose(
    privacy_client, repository, settings
):
    lead_id = await _capture(privacy_client, settings)
    response = await privacy_client.post(
        f"/v1/privacy/leads/{lead_id}/consents/revocation",
        json={"finalidades": ["contato_comercial"]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["revogadas"] == ["contato_comercial"]
    revoked = [
        item for item in repository.consent_logs
        if item["lead_id"] == lead_id and item["revogado_em"] is not None
    ]
    active = [
        item for item in repository.consent_logs
        if item["lead_id"] == lead_id and item["revogado_em"] is None
    ]
    assert revoked
    assert active
    assert all("contato_comercial" not in item["finalidades"] for item in active)

    await _capture(privacy_client, settings, contact="ana@EXAMPLE.com")
    active_after = [
        item for item in repository.consent_logs
        if item["lead_id"] == lead_id and item["revogado_em"] is None
    ]
    assert all("contato_comercial" not in item["finalidades"] for item in active_after)


async def test_privacy_routes_require_privacidade_role(client, repository, settings):
    lead_id = await _capture(client, settings)
    admin = principal("admin")

    async def admin_principal():
        return admin

    app.dependency_overrides[get_principal] = admin_principal
    try:
        response = await client.post(
            f"/v1/privacy/leads/{lead_id}/consents/revocation",
            json={"finalidades": ["contato_comercial"]},
        )
        assert response.status_code == 403
        assert response.json()["code"] == "FORBIDDEN"
    finally:
        app.dependency_overrides.pop(get_principal, None)


async def test_register_correct_and_port_privacy_request(privacy_client, repository, settings):
    lead_id = await _capture(privacy_client, settings)

    created = await privacy_client.post(
        "/v1/privacy/requests", json={"lead_id": str(lead_id), "tipo": "acesso"}
    )
    assert created.status_code == 201, created.text
    pedido_id = UUID(created.json()["pedido_id"])
    assert any(item["id"] == pedido_id for item in repository.privacy_requests)

    corrected = await privacy_client.patch(
        f"/v1/privacy/leads/{lead_id}", json={"email": "novo@example.com"}
    )
    assert corrected.status_code == 200, corrected.text
    lead = next(item for item in repository.leads.values() if item["id"] == lead_id)
    assert lead["email"] == "novo@example.com"

    portability = await privacy_client.get(f"/v1/privacy/leads/{lead_id}/portability")
    assert portability.status_code == 200, portability.text
    body = portability.json()["dados"]
    assert body["lead"]["id"] == str(lead_id)
    assert body["consentimentos"]
    assert body["eventos"]

    requests = await privacy_client.get(f"/v1/privacy/requests?lead_id={lead_id}")
    assert requests.status_code == 200
    assert {item["resultado"] for item in requests.json()["pedidos"]} >= {
        "CORRIGIDO", "PORTADO"
    }

    audit = await privacy_client.get("/v1/privacy/audit")
    assert audit.status_code == 200
    assert {item["acao"] for item in audit.json()["auditoria"]} >= {
        "PRIVACY_REQUEST_REGISTRADA", "LEAD_CORRIGIDO", "LEAD_PORTADO"
    }


async def test_elimination_propagates_and_keeps_auditable_tombstone(
    privacy_client, repository, settings
):
    lead_id = await _capture(privacy_client, settings)
    response = await privacy_client.request(
        "DELETE",
        f"/v1/privacy/leads/{lead_id}",
        json=PrivacyEliminationIn().model_dump(),
    )

    assert response.status_code == 200, response.text
    assert response.json()["code"] == "LEAD_ELIMINADO"
    assert all(item["id"] != lead_id for item in repository.leads.values())
    assert all(item["lead_id"] != lead_id for item in repository.consent_logs)
    assert all(item.get("lead_id") != lead_id for item in repository.events)
    assert all(item["lead_id"] != lead_id for item in repository.notifications)
    assert all(item.get("lead_id") != lead_id for item in repository.capture_requests.values())
    assert all(
        item["lead_id"] is None and item["status"] == "concluido"
        for item in repository.privacy_requests
    )
    assert any(item["acao"] == "LEAD_ELIMINADO" for item in repository.privacy_audit)
    assert repository.tombstones

    repeated = await privacy_client.delete(f"/v1/privacy/leads/{lead_id}")
    assert repeated.status_code == 404
