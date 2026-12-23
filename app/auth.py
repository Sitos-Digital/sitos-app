from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from fastapi import Request
from jwt import PyJWKClient

from app.errors import ApiError
from app.repository import PostgresRepository
from app.settings import Settings


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str
    user_id: UUID


_jwk_clients: dict[str, PyJWKClient] = {}


def _claim_path(claims: dict[str, Any], path: str) -> Any:
    value: Any = claims
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _roles_from_claims(claims: dict[str, Any], settings: Settings) -> set[str]:
    raw = _claim_path(claims, settings.oidc_roles_claim)
    if raw is None:
        raw = claims.get("roles")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return set()
    return {str(item).strip().lower() for item in raw if str(item).strip()}


def decode_oidc_claims(token: str, settings: Settings) -> dict[str, Any]:
    if not settings.oidc_jwks_url or not settings.oidc_issuer or not settings.oidc_audience:
        raise ApiError(503, "OIDC_NOT_CONFIGURED", "OIDC não configurado para o dashboard.")
    client = _jwk_clients.get(settings.oidc_jwks_url)
    if client is None:
        client = PyJWKClient(settings.oidc_jwks_url)
        _jwk_clients[settings.oidc_jwks_url] = client
    try:
        signing_key = client.get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "sub"]},
        )
    except Exception as exc:
        raise ApiError(401, "UNAUTHENTICATED", "Token OIDC inválido ou expirado.") from exc


async def resolve_principal(
    request: Request,
    authorization: str | None,
    settings: Settings,
    repository: PostgresRepository,
    session_subject: str | None = None,
) -> Principal:
    if settings.dashboard_auth_mode == "dev":
        if not settings.dashboard_dev_subject:
            raise ApiError(503, "DEV_AUTH_NOT_CONFIGURED", "DASHBOARD_DEV_SUBJECT não configurado.")
        subject = settings.dashboard_dev_subject
        claimed_roles: set[str] = set()
    elif authorization and authorization.lower().startswith("bearer "):
        claims = decode_oidc_claims(authorization.split(" ", 1)[1].strip(), settings)
        subject = str(claims.get("sub") or "")
        claimed_roles = _roles_from_claims(claims, settings)
        if not subject:
            raise ApiError(401, "UNAUTHENTICATED", "Token sem assunto.")
    elif session_subject:
        subject = session_subject
        claimed_roles = set()
    else:
        raise ApiError(401, "UNAUTHENTICATED", "Informe o token OIDC no cabeçalho Authorization.")

    try:
        with repository.read() as tx:
            user = tx.get_app_user(subject)
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao verificar permissões.") from exc
    if not user or not user.ativa:
        raise ApiError(403, "FORBIDDEN", "Usuário sem acesso ao dashboard.")
    if claimed_roles and user.role not in claimed_roles:
        raise ApiError(403, "FORBIDDEN", "Papel do token divergente do usuário autorizado.")
    if (
        not claimed_roles
        and settings.dashboard_roles_claim_required
        and settings.dashboard_auth_mode != "dev"
        and not session_subject
    ):
        raise ApiError(403, "FORBIDDEN", "Token sem papel autorizado.")
    return Principal(subject=subject, role=user.role, user_id=user.id)
