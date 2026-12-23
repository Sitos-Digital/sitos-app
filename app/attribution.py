from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.errors import validation_error
from app.schemas import AttributionIn
from app.settings import Settings

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CONTENT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")


@dataclass(frozen=True)
class Attribution:
    utm_source: str | None
    utm_medium: str | None
    utm_campaign: str | None
    utm_content: str | None
    raw_attribution: dict[str, str]


def _lower_trim(value: str | None) -> str | None:
    if value is None:
        return None
    collapsed = " ".join(value.split()).lower()
    return collapsed or None


def normalize_attribution(value: AttributionIn, settings: Settings) -> Attribution:
    allowed_params = set(settings.setting("ALLOWED_UTM_PARAMS"))
    supplied = value.model_dump(exclude_none=True)
    unsupported = set(supplied) - allowed_params
    if unsupported:
        raise validation_error({key: "Parametro de atribuicao nao permitido." for key in sorted(unsupported)})

    source = _lower_trim(value.utm_source)
    medium = _lower_trim(value.utm_medium)
    campaign = _lower_trim(value.utm_campaign)
    content = _lower_trim(value.utm_content)
    errors: dict[str, str] = {}

    if source and source not in settings.setting("ALLOWED_UTM_SOURCE"):
        errors["utm_source"] = "Origem de atribuicao nao permitida."
    if medium and medium not in settings.setting("ALLOWED_UTM_MEDIUM"):
        errors["utm_medium"] = "Meio de atribuicao nao permitido."
    if campaign and (not SLUG_PATTERN.match(campaign) or len(campaign) > 100):
        errors["utm_campaign"] = "Campanha deve ser um slug valido."
    if content and not CONTENT_PATTERN.fullmatch(content):
        errors["utm_content"] = (
            "Conteudo deve começar com letra ou numero e conter ate 80 caracteres "
            "usando letras, numeros, hifen ou sublinhado."
        )
    if errors:
        raise validation_error(errors)

    normalized = {
        key: resolved
        for key, resolved in (
            ("utm_source", source),
            ("utm_medium", medium),
            ("utm_campaign", campaign),
            ("utm_content", content),
        )
        if resolved is not None
    }
    return Attribution(
        utm_source=source,
        utm_medium=medium,
        utm_campaign=campaign,
        utm_content=content,
        raw_attribution=normalized,
    )


def fingerprint_payload(data: dict[str, Any]) -> str:
    import hashlib
    import json

    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
