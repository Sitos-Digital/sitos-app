from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.attribution import fingerprint_payload, normalize_attribution
from app.errors import ApiError, validation_error
from app.normalize import normalize_text, resolve_contact
from app.repository import EventRecord, PostgresRepository
from app.schemas import CaptureIn
from app.sentry_monitoring import capture_failure, count_funnel_event
from app.settings import Settings

IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,254}$")
CONTROL_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class CaptureOutcome:
    status_code: int
    response: dict[str, Any]


def validate_idempotency_key(key: str | None) -> str:
    if not key or not IDEMPOTENCY_KEY_PATTERN.match(key):
        raise ApiError(
            400,
            "INVALID_IDEMPOTENCY_KEY",
            "Informe uma chave de idempotencia opaca e valida.",
        )
    return key


def validate_occurred_at(value: datetime, settings: Settings) -> datetime:
    moment = value.astimezone(timezone.utc)
    skew = timedelta(minutes=int(settings.setting("CLOCK_SKEW_MINUTES")))
    if moment > datetime.now(timezone.utc) + skew:
        raise validation_error({"occurred_at": "Data fora da tolerancia permitida."})
    return moment


def _text_field(value: str | None, field: str, *, required: bool, maximum: int) -> str | None:
    if value is None or not value.strip():
        if required:
            raise validation_error({field: "Campo obrigatorio."})
        return None
    if CONTROL_PATTERN.search(value):
        raise validation_error({field: "Caracteres de controle nao sao permitidos."})
    normalized = normalize_text(value)
    if len(normalized) < (2 if field == "nome" else 1) or len(normalized) > maximum:
        raise validation_error({field: "Tamanho invalido."})
    return normalized


def normalize_capture(payload: CaptureIn, settings: Settings, tx: Any) -> dict[str, Any]:
    errors: dict[str, str] = {}
    landing = tx.get_landing_page(payload.landing_page_slug)
    if not landing:
        errors["landing_page_slug"] = "Landing page ativa nao encontrada."

    service_type = tx.get_service_type(payload.service_type_slug)
    if not service_type:
        errors["service_type_slug"] = "Tipo de servico ativo nao encontrado."

    consent_version = tx.get_consent_version(payload.consent.version)
    if not consent_version:
        errors["consent.version"] = "Versao de consentimento ativa nao encontrada."

    benefit_slug = settings.setting("BENEFIT_SLUG")
    benefit = tx.get_benefit(benefit_slug)
    if not benefit:
        errors["benefit"] = "Beneficio ativo nao configurado."

    if payload.segmento not in settings.setting("ACTIVE_SEGMENTS"):
        errors["segmento"] = "Segmento inativo."

    if payload.consent.accepted is not True:
        errors["consent.accepted"] = "Consentimento explicito e obrigatorio."

    required_purposes = set(consent_version.finalidades.get("obrigatorias", [])) if consent_version else set()
    optional_purposes = set(consent_version.finalidades.get("opcionais", [])) if consent_version else set()
    supplied_purposes = set(payload.consent.purposes)
    if consent_version and not required_purposes.issubset(supplied_purposes):
        errors["consent.purposes"] = "Finalidades obrigatorias nao aceitas."
    if consent_version and not supplied_purposes.issubset(required_purposes | optional_purposes):
        errors["consent.purposes"] = "Finalidade de consentimento desconhecida."

    if errors:
        raise validation_error(errors)

    attribution = normalize_attribution(payload.attribution, settings)
    occurred_at = validate_occurred_at(payload.occurred_at, settings)
    nome = _text_field(payload.nome, "nome", required=True, maximum=120)
    empresa = _text_field(payload.empresa, "empresa", required=False, maximum=120)
    contact_fields = [payload.contato, payload.email, payload.telefone]
    if sum(value is not None for value in contact_fields) > 1:
        raise validation_error({"contato": "Informe um unico canal de contato."})
    try:
        contact_display, contact_key = resolve_contact(
            payload.contato, payload.email, payload.telefone
        )
    except ValueError as exc:
        raise validation_error({"contato": str(exc)}) from exc

    is_email = contact_key.startswith("email:")
    campaign_id, post_id = None, None
    if attribution.utm_campaign:
        campaign_id, post_id = tx.find_attribution_target(attribution.utm_campaign)

    commercial = settings.funnel["commercial"]
    owner = tx.get_app_user(commercial["external_subject"])
    if not owner:
        raise validation_error({"responsavel": "Responsavel comercial nao configurado."})

    dedup_scope = f"campaign:{campaign_id or 'sem-campanha'}:{contact_key}"
    return {
        "nome": nome,
        "email": contact_display if is_email else None,
        "email_key": contact_key.split(":", 1)[1] if is_email else None,
        "phone_e164": None if is_email else contact_display,
        "empresa": empresa,
        "segmento": payload.segmento,
        "service_type_id": service_type.id,
        "service_type_slug": service_type.slug,
        "porte_equipe": payload.porte_equipe,
        "landing_page_id": landing.id,
        "landing_page_slug": landing.slug,
        "campaign_id": campaign_id,
        "post_id": post_id,
        "responsavel_id": owner.id,
        "visit_id": payload.visit_id,
        "dedup_scope_key": dedup_scope,
        "occurred_at": occurred_at,
        "consent_version": consent_version,
        "consent_purposes": sorted(supplied_purposes),
        "attribution": attribution,
        "benefit": benefit,
    }


def _fingerprint_data(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "nome": data["nome"],
        "email_key": data["email_key"],
        "phone_e164": data["phone_e164"],
        "empresa": data["empresa"],
        "segmento": data["segmento"],
        "service_type_slug": data["service_type_slug"],
        "porte_equipe": data["porte_equipe"],
        "landing_page_slug": data["landing_page_slug"],
        "visit_id": str(data["visit_id"]),
        "campaign_id": str(data["campaign_id"]) if data["campaign_id"] else None,
        "consent_version": data["consent_version"].versao,
        "consent_purposes": data["consent_purposes"],
        "attribution": data["attribution"].raw_attribution,
    }


def _event_base(data: dict[str, Any], request_id: UUID) -> dict[str, Any]:
    attribution = data["attribution"]
    return {
        "ocorrido_em": data["occurred_at"],
        "origem": "api",
        "visit_id": data["visit_id"],
        "capture_request_id": request_id,
        "campaign_id": data["campaign_id"],
        "post_id": data["post_id"],
        "landing_page_id": data["landing_page_id"],
        "utm_source": attribution.utm_source,
        "utm_medium": attribution.utm_medium,
        "utm_campaign": attribution.utm_campaign,
        "utm_content": attribution.utm_content,
        "segmento": data["segmento"],
        "tipo_servico": data["service_type_slug"],
        "propriedades": {"raw_attribution": attribution.raw_attribution},
    }


def capture_lead(
    payload: CaptureIn,
    key: str,
    settings: Settings,
    repository: PostgresRepository,
) -> CaptureOutcome:
    validated_key = validate_idempotency_key(key)
    try:
        with repository.transaction() as tx:
            data = normalize_capture(payload, settings, tx)
            fingerprint = fingerprint_payload(_fingerprint_data(data))
            expires_at = datetime.now(timezone.utc) + timedelta(
                hours=int(settings.setting("CAPTURE_KEY_TTL_HOURS"))
            )
            request, created = tx.begin_capture_request(validated_key, fingerprint, expires_at)

            if not created:
                if request.fingerprint != fingerprint:
                    capture_failure(
                        "deduplication",
                        reason_code="IDEMPOTENCY_KEY_REUSE",
                        attribution=data["attribution"],
                        landing_page_slug=data["landing_page_slug"],
                    )
                    raise ApiError(409, "IDEMPOTENCY_KEY_REUSE", "Chave ja usada com outro conteudo.")
                if request.status == "em_processo":
                    capture_failure(
                        "deduplication",
                        reason_code="IDEMPOTENCY_IN_PROGRESS",
                        attribution=data["attribution"],
                        landing_page_slug=data["landing_page_slug"],
                    )
                    raise ApiError(409, "IDEMPOTENCY_IN_PROGRESS", "Captura ainda em processamento.")
                if request.status == "concluida" and request.resposta:
                    response = dict(request.resposta)
                    response["code"] = "CAPTURE_DUPLICATE"
                    response["message"] = (
                        "Reenvio identico detectado. Nao criamos um novo cadastro."
                    )
                    response["deduplicated"] = True
                    return CaptureOutcome(status_code=200, response=response)

            lead_id, lead_created = tx.upsert_lead(
                {
                    field: value
                    for field, value in data.items()
                    if field in {
                        "nome", "email", "email_key", "phone_e164", "empresa", "segmento",
                        "service_type_id", "porte_equipe", "landing_page_id", "campaign_id",
                        "post_id", "responsavel_id", "visit_id", "dedup_scope_key",
                    }
                }
            )
            consent_version = data["consent_version"]
            blocked = tx.revoked_purposes(lead_id, consent_version.id)
            data["consent_purposes"] = [
                purpose for purpose in data["consent_purposes"] if purpose not in blocked
            ]
            if lead_created or not tx.has_consent(
                lead_id, consent_version.id, data["consent_purposes"]
            ):
                tx.add_consent_log(
                    lead_id, consent_version.id, data["consent_purposes"], data["occurred_at"]
                )

            event_base = _event_base(data, request.id)
            if lead_created:
                tx.insert_event(
                    EventRecord(
                        tipo="lead_created",
                        lead_id=lead_id,
                        ator_tipo="system",
                        propriedades={
                            **event_base["propriedades"],
                            "consent_version": consent_version.versao,
                            "consent_purposes": data["consent_purposes"],
                        },
                        **{k: v for k, v in event_base.items() if k != "propriedades"},
                    )
                )
                count_funnel_event(
                    "lead_created",
                    attribution=data["attribution"],
                    landing_page_slug=data["landing_page_slug"],
                    campaign_id=str(data["campaign_id"]) if data["campaign_id"] else "unknown",
                )
            delivered_at = datetime.now(timezone.utc)
            tx.insert_event(
                EventRecord(
                    tipo="benefit_delivered",
                    lead_id=lead_id,
                    ator_tipo="system",
                    propriedades={
                        **event_base["propriedades"],
                        "benefit_asset_id": str(data["benefit"].id),
                        "slug": data["benefit"].slug,
                        "versao": data["benefit"].versao,
                        "entregue_em": delivered_at.isoformat(),
                        "canal": "confirmacao_landing",
                    },
                    **{k: v for k, v in event_base.items() if k != "propriedades"},
                )
            )
            tx.queue_notification(lead_id, data["responsavel_id"])

            response = {
                "code": "CAPTURE_CREATED" if lead_created else "CAPTURE_DUPLICATE",
                "message": (
                    "Recebemos seu pedido. A planilha esta disponivel agora."
                    if lead_created
                    else "Ja identificamos este contato. Nao criamos um novo cadastro."
                ),
                "lead_id": str(lead_id),
                "benefit_url": data["benefit"].url,
                "deduplicated": not lead_created,
            }
            tx.finish_capture_request(validated_key, "concluida", lead_id, response)
            return CaptureOutcome(
                status_code=201 if lead_created else 200,
                response=response,
            )
    except ApiError:
        raise
    except Exception:
        capture_failure(
            "capture",
            reason_code="UNEXPECTED_ERROR",
            attribution=payload.attribution,
            landing_page_slug=payload.landing_page_slug,
        )
        try:
            with repository.transaction() as tx:
                tx.fail_capture_request(validated_key)
        except Exception:
            pass
        raise
