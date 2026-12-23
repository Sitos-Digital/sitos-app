from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.attribution import fingerprint_payload, normalize_attribution
from app.capture import validate_idempotency_key, validate_occurred_at
from app.errors import ApiError
from app.repository import EventRecord, PostgresRepository
from app.schemas import EventIn
from app.sentry_monitoring import count_funnel_event
from app.settings import Settings

@dataclass(frozen=True)
class EventOutcome:
    status_code: int
    response: dict[str, Any]


def record_event(
    payload: EventIn,
    key: str,
    settings: Settings,
    repository: PostgresRepository,
) -> EventOutcome:
    validated_key = validate_idempotency_key(key)
    with repository.transaction() as tx:
        landing = tx.get_landing_page(payload.landing_page_slug)
        if not landing:
            from app.errors import validation_error
            raise validation_error({"landing_page_slug": "Landing page ativa nao encontrada."})

        attribution = normalize_attribution(payload.attribution, settings)
        occurred_at = validate_occurred_at(payload.occurred_at, settings)
        fingerprint = fingerprint_payload(
            {
                "tipo": payload.tipo,
                "visit_id": str(payload.visit_id),
                "landing_page_slug": landing.slug,
                "attribution": attribution.raw_attribution,
            }
        )
        existing = tx.get_event_by_key(validated_key)
        if existing:
            if existing["fingerprint"] != fingerprint:
                raise ApiError(409, "IDEMPOTENCY_KEY_REUSE", "Chave ja usada com outro evento.")
            return EventOutcome(
                status_code=200,
                response={"code": "EVENT_DUPLICATE", "evento_id": str(existing["id"]), "deduplicated": True},
            )

        if payload.tipo == "form_start" and tx.has_form_start(payload.visit_id, landing.id):
            return EventOutcome(
                status_code=200,
                response={"code": "EVENT_DUPLICATE", "deduplicated": True, "motivo": "form_start_ja_registrado"},
            )

        event_id = tx.insert_event(
            EventRecord(
                tipo=payload.tipo,
                ocorrido_em=occurred_at,
                origem="landing",
                visit_id=payload.visit_id,
                landing_page_id=landing.id,
                utm_source=attribution.utm_source,
                utm_medium=attribution.utm_medium,
                utm_campaign=attribution.utm_campaign,
                utm_content=attribution.utm_content,
                segmento=landing.variante,
                propriedades={"raw_attribution": attribution.raw_attribution},
                chave_idempotencia=validated_key,
                fingerprint=fingerprint,
            )
        )
        count_funnel_event(
            payload.tipo,
            attribution=attribution,
            landing_page_slug=landing.slug,
        )
        return EventOutcome(
            status_code=201,
            response={"code": "EVENT_RECORDED", "evento_id": str(event_id), "deduplicated": False},
        )
