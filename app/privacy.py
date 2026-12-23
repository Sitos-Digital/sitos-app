from __future__ import annotations

import argparse
import hashlib
import hmac
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from app.errors import ApiError, validation_error
from app.normalize import normalize_email, normalize_phone, normalize_text
from app.repository import PostgresRepository
from app.schemas import (
    PrivacyCorrectionIn,
    PrivacyEliminationIn,
    PrivacyRequestIn,
    PrivacyRevocationIn,
)
from app.settings import Settings


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def titular_hash(settings: Settings, lead: dict[str, Any]) -> str:
    source = lead.get("email_key") or lead.get("phone_e164")
    if not source:
        raise ApiError(409, "LEAD_SEM_IDENTIFICADOR", "Lead sem identificador para pseudonimização.")
    digest = hmac.new(
        settings.privacy_hash_pepper.encode("utf-8"),
        str(source).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest


def require_privacidade(principal: Any) -> None:
    if getattr(principal, "role", None) != "privacidade":
        raise ApiError(403, "FORBIDDEN", "Papel privacidade obrigatório.")


def _allowed_purposes(settings: Settings) -> set[str]:
    consent = settings.funnel.get("consent", {})
    return set(consent.get("finalidades_obrigatorias", [])) | set(
        consent.get("finalidades_opcionais", [])
    )


def register_request(
    repository: PostgresRepository,
    payload: PrivacyRequestIn,
    principal: Any,
    settings: Settings,
) -> UUID:
    require_privacidade(principal)
    with repository.transaction() as tx:
        lead = tx.get_privacy_lead(payload.lead_id)
        if not lead:
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        pseudonym = titular_hash(settings, lead)
        request_id = tx.insert_privacy_request(
            lead["id"], payload.tipo, principal.user_id, pseudonym
        )
        tx.insert_privacy_audit(
            "PRIVACY_REQUEST_REGISTRADA",
            principal.subject,
            principal.user_id,
            pseudonym,
            lead["id"],
            request_id,
            {"tipo": payload.tipo},
        )
        return request_id


def revoke_consent(
    repository: PostgresRepository,
    lead_id: UUID,
    payload: PrivacyRevocationIn,
    principal: Any,
    settings: Settings,
) -> dict[str, Any]:
    require_privacidade(principal)
    allowed = _allowed_purposes(settings)
    unknown = set(payload.finalidades) - allowed
    if unknown:
        raise validation_error(
            {"finalidades": "Finalidade desconhecida: " + ", ".join(sorted(unknown))}
        )
    with repository.transaction() as tx:
        lead = tx.get_privacy_lead(lead_id)
        if not lead:
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        pseudonym = titular_hash(settings, lead)
        request_id = tx.insert_privacy_request(
            lead_id, "revogacao", principal.user_id, pseudonym
        )
        revoked = tx.revoke_consent(
            lead_id, payload.finalidades, datetime.now(timezone.utc)
        )
        result = "REVOGADO" if revoked else "REVOGADO_SEM_REGISTRO"
        tx.complete_privacy_request(request_id, result)
        tx.insert_privacy_audit(
            "CONSENTIMENTO_REVOGADO",
            principal.subject,
            principal.user_id,
            pseudonym,
            lead_id,
            request_id,
            {"finalidades": revoked},
        )
    return {"request_id": str(request_id), "revogadas": revoked, "resultado": result}


def correct_lead(
    repository: PostgresRepository,
    lead_id: UUID,
    payload: PrivacyCorrectionIn,
    principal: Any,
    settings: Settings,
) -> dict[str, Any]:
    require_privacidade(principal)
    fields: dict[str, Any] = {}
    errors: dict[str, str] = {}
    if payload.nome is not None:
        nome = normalize_text(payload.nome)
        if len(nome) < 2:
            errors["nome"] = "Nome muito curto."
        else:
            fields["nome"] = nome
    if payload.empresa is not None:
        empresa = normalize_text(payload.empresa)
        if not empresa:
            errors["empresa"] = "Empresa muito curta."
        else:
            fields["empresa"] = empresa
    if payload.email is not None:
        try:
            display, key = normalize_email(payload.email)
            fields["email"] = display
            fields["email_key"] = key
        except ValueError as exc:
            errors["email"] = str(exc)
    if payload.telefone is not None:
        try:
            fields["phone_e164"] = normalize_phone(payload.telefone)
        except ValueError as exc:
            errors["telefone"] = str(exc)
    if errors:
        raise validation_error(errors)

    with repository.transaction() as tx:
        lead = tx.get_privacy_lead(lead_id)
        if not lead:
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        pseudonym = titular_hash(settings, lead)
        request_id = tx.insert_privacy_request(
            lead_id, "correcao", principal.user_id, pseudonym
        )
        if not tx.correct_lead(lead_id, fields):
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        tx.complete_privacy_request(request_id, "CORRIGIDO")
        tx.insert_privacy_audit(
            "LEAD_CORRIGIDO",
            principal.subject,
            principal.user_id,
            pseudonym,
            lead_id,
            request_id,
            {"campos": sorted(fields)},
        )
    return {
        "request_id": str(request_id),
        "campos": sorted(key for key in fields if key != "email_key"),
    }


def export_lead(
    repository: PostgresRepository, lead_id: UUID, principal: Any, settings: Settings
) -> dict[str, Any]:
    require_privacidade(principal)
    with repository.transaction() as tx:
        lead = tx.get_privacy_lead(lead_id)
        if not lead:
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        pseudonym = titular_hash(settings, lead)
        request_id = tx.insert_privacy_request(
            lead_id, "portabilidade", principal.user_id, pseudonym
        )
        consents = tx.get_consent_logs(lead_id)
        events = tx.get_lead_events(lead_id)
        tx.complete_privacy_request(request_id, "PORTADO")
        tx.insert_privacy_audit(
            "LEAD_PORTADO",
            principal.subject,
            principal.user_id,
            pseudonym,
            lead_id,
            request_id,
            {"total_eventos": len(events)},
        )
    return _jsonable(
        {
            "request_id": request_id,
            "lead": lead,
            "consentimentos": consents,
            "eventos": events,
        }
    )


def eliminate_lead(
    repository: PostgresRepository,
    lead_id: UUID,
    payload: PrivacyEliminationIn,
    principal: Any,
    settings: Settings,
) -> dict[str, Any]:
    require_privacidade(principal)
    with repository.transaction() as tx:
        lead = tx.get_privacy_lead(lead_id)
        if not lead:
            raise ApiError(404, "LEAD_NAO_ENCONTRADO", "Lead não encontrado.")
        pseudonym = titular_hash(settings, lead)
        request_id = tx.insert_privacy_request(
            lead_id, "eliminacao", principal.user_id, pseudonym
        )
        tx.eliminate_lead(
            lead_id,
            pseudonym,
            request_id,
            principal.subject,
            principal.user_id,
            payload.motivo,
        )
    return {"request_id": str(request_id), "code": "LEAD_ELIMINADO"}


def list_requests(
    repository: PostgresRepository, principal: Any, lead_id: UUID | None = None
) -> dict[str, Any]:
    require_privacidade(principal)
    with repository.read() as tx:
        requests = tx.list_privacy_requests(lead_id)
    return {"pedidos": _jsonable(requests)}


def list_audit(repository: PostgresRepository, principal: Any) -> dict[str, Any]:
    require_privacidade(principal)
    with repository.read() as tx:
        events = tx.list_privacy_audit()
    return {"auditoria": _jsonable(events)}


def reapply_tombstones(repository: PostgresRepository, settings: Settings) -> int:
    actor = "sistema:backup-restore"
    reapplied = 0
    with repository.transaction() as tx:
        for lead in tx.list_leads_for_tombstone_scan():
            pseudonym = titular_hash(settings, lead)
            tombstone = tx.get_tombstone(pseudonym)
            if not tombstone:
                continue
            tx.eliminate_lead(
                lead["id"],
                pseudonym,
                tombstone.get("privacy_request_id"),
                actor,
                None,
                tombstone.get("motivo") or "BACKUP_RESTAURADO",
                reapplied=True,
            )
            reapplied += 1
    return reapplied


def main() -> None:
    parser = argparse.ArgumentParser(description="Operações de privacidade do funil.")
    parser.add_argument(
        "--reapply-tombstones",
        action="store_true",
        help="Reaplica eliminações após restauração de backup.",
    )
    args = parser.parse_args()
    if not args.reapply_tombstones:
        parser.error("Informe --reapply-tombstones.")
    settings = Settings.from_env()
    if not settings.database_url:
        raise SystemExit("DATABASE_URL nao configurado.")
    repository = PostgresRepository(settings.database_url)
    print({"reaplicados": reapply_tombstones(repository, settings)})


if __name__ == "__main__":
    main()
