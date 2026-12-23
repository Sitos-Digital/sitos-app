from __future__ import annotations

import copy
from datetime import datetime, timezone
from uuid import uuid4

from app.settings import Settings


def capture_payload(settings: Settings, **changes) -> dict:
    payload = {
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "landing_page_slug": settings.funnel["landing_pages"][0]["slug"],
        "visit_id": str(uuid4()),
        "nome": "Ana Souza",
        "contato": "ana@EXAMPLE.com",
        "empresa": "Ana Servicos",
        "segmento": "autonomo",
        "service_type_slug": "eletricista",
        "porte_equipe": 1,
        "consent": {
            "accepted": True,
            "version": settings.funnel["consent"]["versao"],
            "purposes": ["atendimento", "material_gastos"],
        },
        "attribution": {},
    }
    for key, value in changes.items():
        if key in {"consent", "attribution"} and isinstance(value, dict):
            payload[key].update(value)
        else:
            payload[key] = value
    return copy.deepcopy(payload)


def event_payload(settings: Settings, tipo: str = "landing_view", **changes) -> dict:
    payload = {
        "tipo": tipo,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "visit_id": str(uuid4()),
        "landing_page_slug": settings.funnel["landing_pages"][0]["slug"],
        "attribution": {},
    }
    for key, value in changes.items():
        if key == "attribution" and isinstance(value, dict):
            payload[key].update(value)
        else:
            payload[key] = value
    return payload
