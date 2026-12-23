from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import UUID

from app.business_hours import next_opening
from app.repository import PostgresRepository
from app.sentry_monitoring import capture_failure
from app.settings import Settings


def webhook_failure_code(error: BaseException) -> str:
    if isinstance(error, urllib.error.HTTPError):
        return f"WEBHOOK_HTTP_{int(error.code)}"
    if isinstance(error, urllib.error.URLError):
        return "WEBHOOK_NETWORK_ERROR"
    if isinstance(error, TimeoutError):
        return "WEBHOOK_TIMEOUT"
    return "WEBHOOK_FAILED"


class CommercialGateway(Protocol):
    def send(self, owner: dict[str, Any], lead: dict[str, Any], notification_id: UUID) -> None:
        ...


class WebhookGateway:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, owner: dict[str, Any], lead: dict[str, Any], notification_id: UUID) -> None:
        url = self.settings.commercial_webhook_url
        if not url:
            return
        payload = json.dumps(
            {
                "notification_id": str(notification_id),
                "responsavel": owner,
                "lead": {
                    "id": str(lead["id"]),
                    "nome": lead["nome"],
                    "email": lead["email"],
                    "telefone": lead["phone_e164"],
                    "segmento": lead["segmento"],
                    "porte_equipe": lead["porte_equipe"],
                    "tipo_servico": lead["service_type_slug"],
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.settings.commercial_webhook_token:
            headers["Authorization"] = f"Bearer {self.settings.commercial_webhook_token}"
        request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=self.settings.webhook_timeout_seconds) as response:
            if response.status >= 300:
                raise urllib.error.HTTPError(
                    url, response.status, "falha no webhook", response.headers, None
                )


def dispatch_pending(
    repository: PostgresRepository,
    settings: Settings,
    gateway: CommercialGateway,
    limit: int = 20,
) -> dict[str, int]:
    with repository.read() as tx:
        pending = tx.get_due_notifications(limit)
    result = {"enviadas": 0, "agendadas": 0, "falhas": 0}
    commercial = settings.funnel["commercial"]

    for notification in pending:
        now = datetime.now(timezone.utc)
        opening = next_opening(
            now,
            settings.setting("BUSINESS_HOURS"),
            settings.setting("BUSINESS_TZ"),
        )
        if opening > now:
            with repository.transaction() as tx:
                tx.schedule_notification(notification["id"], opening)
            result["agendadas"] += 1
            continue

        with repository.transaction() as tx:
            lead = tx.get_lead_contact(notification["lead_id"])
            owner = tx.get_notification_owner(
                notification["id"],
                commercial["external_subject"],
                commercial["nome"],
            )
        if not lead or not owner:
            with repository.transaction() as tx:
                tx.mark_notification(notification["id"], "falhou", None, "lead_ou_responsavel_ausente")
            capture_failure(
                "notification",
                reason_code="LEAD_OU_RESPONSAVEL_AUSENTE",
                lead_id=notification["lead_id"],
            )
            result["falhas"] += 1
            continue

        try:
            gateway.send(owner, lead, notification["id"])
            with repository.transaction() as tx:
                tx.mark_notification(notification["id"], "enviada", datetime.now(timezone.utc), None)
            result["enviadas"] += 1
        except Exception as exc:
            code = webhook_failure_code(exc)
            with repository.transaction() as tx:
                tx.mark_notification(notification["id"], "falhou", None, code)
            capture_failure(
                "notification",
                reason_code=code,
                lead_id=notification["lead_id"],
            )
            result["falhas"] += 1
    return result
