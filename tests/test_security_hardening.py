from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.auth import resolve_principal
from app.errors import ApiError
from app.middleware import StreamingPayloadLimit
from app.notifications import dispatch_pending, webhook_failure_code
from app.session import COOKIE_NAME, mint_session, read_session
from app.repository import AppUserRecord
from app.settings import Settings
from tests.helpers import capture_payload

pytestmark = pytest.mark.anyio


def test_dev_auth_mode_is_rejected_outside_development(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DASHBOARD_AUTH_MODE", "dev")
    with pytest.raises(RuntimeError, match="DASHBOARD_AUTH_MODE=dev"):
        Settings.from_env()


def test_production_requires_complete_oidc_configuration(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DASHBOARD_AUTH_MODE", "oidc")
    for name in ("OIDC_ISSUER", "OIDC_AUDIENCE", "OIDC_JWKS_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="OIDC"):
        Settings.from_env()


def test_production_requires_session_secret_and_privacy_pepper(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DASHBOARD_AUTH_MODE", "oidc")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example.invalid/realms/sitos")
    monkeypatch.setenv("OIDC_AUDIENCE", "sitos-dashboard")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://idp.example.invalid/realms/sitos/protocol/openid-connect/certs")
    monkeypatch.delenv("DASHBOARD_SESSION_SECRET", raising=False)
    monkeypatch.delenv("PRIVACY_HASH_PEPPER", raising=False)
    with pytest.raises(RuntimeError, match="DASHBOARD_SESSION_SECRET"):
        Settings.from_env()


def test_session_cookie_is_signed_and_time_bounded(settings):
    token = mint_session("demo-privacidade", settings, now=1000)
    assert read_session(token, settings, now=1001) == "demo-privacidade"
    assert read_session(token + "x", settings, now=1001) is None
    assert read_session(token, settings, now=1000 + settings.dashboard_session_ttl_seconds + 1) is None


async def test_request_id_is_generated_by_server(client):
    response = await client.post(
        "/v1/captures",
        json={},
        headers={"X-Request-Id": "cliente-malicioso"},
    )

    request_id = response.headers["X-Request-Id"]
    assert request_id != "cliente-malicioso"
    UUID(request_id)
    assert response.json()["request_id"] == request_id


async def test_utm_content_accepts_only_slug_charset(client, settings):
    invalid = capture_payload(settings, attribution={"utm_content": "<script>;nul\u0000"})
    rejected = await client.post(
        "/v1/captures", headers={"Idempotency-Key": str(uuid4())}, json=invalid
    )
    assert rejected.status_code == 422
    assert "utm_content" in rejected.json()["field_errors"]

    valid = capture_payload(settings, attribution={"utm_content": "variante-a"})
    accepted = await client.post(
        "/v1/captures", headers={"Idempotency-Key": str(uuid4())}, json=valid
    )
    assert accepted.status_code == 201, accepted.text


async def test_webhook_failure_persists_only_stable_code(client, repository, settings, monkeypatch):
    lead_id = UUID((await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(settings),
    )).json()["lead_id"])
    repository.queue_notification(lead_id, None)
    total = len(repository.notifications)
    monkeypatch.setattr(
        "app.notifications.next_opening",
        lambda *args, **kwargs: datetime.now(timezone.utc) - timedelta(days=1),
    )

    class FailingGateway:
        def send(self, owner, lead, notification_id):
            raise RuntimeError("webhook respondeu com token=segredo")

    result = dispatch_pending(repository, settings, FailingGateway())
    assert result["falhas"] == total
    assert all(item["erro_resumo"] == "WEBHOOK_FAILED" for item in repository.notifications)
    assert "segredo" not in str(repository.notifications)


def test_webhook_failure_code_mapping():
    assert webhook_failure_code(RuntimeError("detalhe")) == "WEBHOOK_FAILED"
    assert webhook_failure_code(TimeoutError()) == "WEBHOOK_TIMEOUT"


async def test_cookie_session_requires_csrf_for_mutations(client, repository, settings):
    lead_id = UUID((await client.post(
        "/v1/captures",
        headers={"Idempotency-Key": str(uuid4())},
        json=capture_payload(settings),
    )).json()["lead_id"])
    client.cookies.set(COOKIE_NAME, mint_session("demo-privacidade", settings))

    denied = await client.post(
        "/v1/privacy/requests", json={"lead_id": str(lead_id), "tipo": "acesso"}
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "CSRF_REQUIRED"

    allowed = await client.post(
        "/v1/privacy/requests",
        json={"lead_id": str(lead_id), "tipo": "acesso"},
        headers={"X-CSRF-Protection": "1"},
    )
    assert allowed.status_code == 201, allowed.text


async def test_streaming_payload_limit_rejects_chunked_body_without_content_length(settings):
    messages: list[dict] = []

    async def app(scope, receive, send):
        raise AssertionError("app should not run when payload exceeds the limit")

    async def receive():
        return {"type": "http.request", "body": b"x" * 9000, "more_body": True}

    async def send(message):
        messages.append(message)

    middleware = StreamingPayloadLimit(app, settings)
    await middleware({"type": "http", "path": "/v1/captures"}, receive, send)

    assert messages[0]["status"] == 413
    assert b"PAYLOAD_TOO_LARGE" in messages[1]["body"]


def test_roles_claim_requires_explicit_opt_out(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("DASHBOARD_ROLES_CLAIM_REQUIRED", raising=False)
    assert Settings.from_env().dashboard_roles_claim_required is True
    monkeypatch.setenv("DASHBOARD_ROLES_CLAIM_REQUIRED", "false")
    assert Settings.from_env().dashboard_roles_claim_required is False


def _oidc_settings(settings, required):
    return replace(
        settings,
        environment="production",
        dashboard_auth_mode="oidc",
        oidc_issuer="https://idp.example.invalid/cdn-cgi/access/sso/oidc/client",
        oidc_audience="client",
        oidc_jwks_url="https://idp.example.invalid/cdn-cgi/access/sso/oidc/client/jwks",
        oidc_roles_claim="groups",
        dashboard_roles_claim_required=required,
    )


async def test_oidc_token_without_role_claim_requires_explicit_opt_out(
    monkeypatch, settings, repository
):
    from app import auth

    repository.users["sso-admin"] = AppUserRecord(
        id=uuid4(), external_subject="sso-admin", nome="Admin SSO", role="admin", ativa=True
    )
    monkeypatch.setattr(
        auth,
        "decode_oidc_claims",
        lambda token, config: {"sub": "sso-admin", "groups": []},
    )
    strict = _oidc_settings(settings, True)
    with pytest.raises(ApiError) as exc:
        await resolve_principal(None, "Bearer token", strict, repository)
    assert exc.value.code == "FORBIDDEN"

    relaxed = _oidc_settings(settings, False)
    principal = await resolve_principal(None, "Bearer token", relaxed, repository)
    assert principal.subject == "sso-admin"
    assert principal.role == "admin"


async def test_oidc_token_with_mismatched_role_claim_is_still_rejected(
    monkeypatch, settings, repository
):
    from app import auth

    repository.users["sso-admin"] = AppUserRecord(
        id=uuid4(), external_subject="sso-admin", nome="Admin SSO", role="admin", ativa=True
    )
    monkeypatch.setattr(
        auth,
        "decode_oidc_claims",
        lambda token, config: {"sub": "sso-admin", "groups": ["conteudo"]},
    )
    with pytest.raises(ApiError) as exc:
        await resolve_principal(
            None, "Bearer token", _oidc_settings(settings, False), repository
        )
    assert exc.value.code == "FORBIDDEN"
