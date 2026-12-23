from __future__ import annotations

import os
from typing import Any

ALLOWED_STAGES = {
    "landing_view",
    "lead_created",
    "lead_qualified",
    "failure",
}

ALLOWED_FAILURE_TYPES = {
    "capture",
    "deduplication",
    "notification",
    "qualification",
}

_sentry: Any | None = None


def _clean(value: Any, limit: int = 80) -> str:
    if value is None:
        return "unknown"
    text = str(value).strip()
    return (text[:limit] or "unknown")


def _environment() -> str:
    return _clean(os.getenv("SENTRY_ENVIRONMENT", "development"), 40)


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def init_monitoring() -> None:
    global _sentry
    dsn = os.getenv("SENTRY_DSN")
    if not dsn or _sentry is not None:
        return
    try:
        import sentry_sdk
    except ImportError:
        return
    sentry_sdk.init(
        dsn=dsn,
        environment=_environment(),
        release=os.getenv("SENTRY_RELEASE") or None,
        traces_sample_rate=_float_env("SENTRY_TRACES_SAMPLE_RATE", 0.0),
        send_default_pii=False,
    )
    _sentry = sentry_sdk


def _attributes(
    attribution: Any | None = None,
    landing_page_slug: Any | None = None,
    **extra: Any,
) -> dict[str, str]:
    campaign = getattr(attribution, "utm_campaign", None)
    content = getattr(attribution, "utm_content", None)
    attributes = {
        "environment": _environment(),
        "source": "server",
        "campaign_id": _clean(campaign),
        "utm_content": _clean(content),
        "landing_page_slug": _clean(landing_page_slug),
    }
    for key, value in extra.items():
        attributes[key] = _clean(value)
    return attributes


def count_funnel_event(
    stage: str,
    *,
    attribution: Any | None = None,
    landing_page_slug: Any | None = None,
    **extra: Any,
) -> None:
    if _sentry is None:
        return
    if stage not in ALLOWED_STAGES:
        raise ValueError(f"Estagio de funil nao permitido: {stage}")
    attributes = _attributes(attribution, landing_page_slug, **extra)
    try:
        _sentry.metrics.count(f"funnel.{stage}", 1, attributes=attributes)
    except Exception:
        return


def capture_lead_qualified(
    lead_id: Any,
    *,
    campaign_id: Any = None,
    score: Any = None,
    owner_id: Any = None,
    landing_page_slug: Any = None,
    attribution: Any | None = None,
) -> None:
    if _sentry is None:
        return
    attributes = _attributes(
        attribution,
        landing_page_slug,
        campaign_id=campaign_id,
        score=score,
        owner_id=owner_id,
    )
    try:
        with _sentry.push_scope() as scope:
            scope.set_tag("funnel.event", "lead_qualified")
            scope.set_tag("campaign_id", attributes["campaign_id"])
            scope.set_tag("lead_id", _clean(lead_id))
            scope.set_level("info")
            _sentry.capture_message(
                f"lead_qualified:{_clean(lead_id)}",
                level="info",
            )
    except Exception:
        return
    count_funnel_event(
        "lead_qualified",
        attribution=attribution,
        landing_page_slug=landing_page_slug,
        campaign_id=campaign_id,
        score=score,
        owner_id=owner_id,
    )


def capture_failure(
    failure_type: str,
    *,
    reason_code: str,
    attribution: Any | None = None,
    landing_page_slug: Any | None = None,
    lead_id: Any | None = None,
) -> None:
    if _sentry is None:
        return
    if failure_type not in ALLOWED_FAILURE_TYPES:
        raise ValueError(f"Tipo de falha nao permitido: {failure_type}")
    attributes = _attributes(
        attribution,
        landing_page_slug,
        failure_type=failure_type,
        reason_code=reason_code,
        lead_id=lead_id,
    )
    try:
        with _sentry.push_scope() as scope:
            scope.set_tag("funnel.event", "operational_failure")
            scope.set_tag("funnel.failure_type", failure_type)
            scope.set_tag("reason_code", _clean(reason_code))
            scope.set_tag("campaign_id", attributes["campaign_id"])
            scope.set_level("error")
            _sentry.capture_message(
                f"funil_failure:{failure_type}",
                level="error",
            )
    except Exception:
        return
    count_funnel_event(
        "failure",
        attribution=attribution,
        landing_page_slug=landing_page_slug,
        failure_type=failure_type,
        reason_code=reason_code,
        lead_id=lead_id,
    )
