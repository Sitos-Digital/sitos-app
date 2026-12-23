from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator
from uuid import UUID, uuid4

from app.repository import (
    BenefitRecord,
    CaptureRequestRecord,
    ConsentVersionRecord,
    LandingPageRecord,
    ServiceTypeRecord,
    AppUserRecord,
)
from app.settings import Settings


class FakeRepository:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        funnel = settings.funnel
        self.landing_pages = {
            item["slug"]: LandingPageRecord(
                id=uuid4(), slug=item["slug"], variante=item["variante"],
                headline=item["headline"], cta=item["cta"], status="ativa",
            )
            for item in funnel["landing_pages"]
        }
        consent = funnel["consent"]
        self.consents = {
            consent["versao"]: ConsentVersionRecord(
                id=uuid4(), versao=consent["versao"], texto=consent["texto"],
                finalidades={
                    "obrigatorias": consent["finalidades_obrigatorias"],
                    "opcionais": consent["finalidades_opcionais"],
                },
                url_politica=consent["url_politica"], ativa=True,
            )
        }
        self.services = {
            item["slug"]: ServiceTypeRecord(
                id=uuid4(), slug=item["slug"], rotulo=item["label"], ativa=True
            )
            for item in funnel["service_types"]
        }
        benefit = funnel["benefit"]
        self.benefits = {
            benefit["slug"]: BenefitRecord(
                id=uuid4(), slug=benefit["slug"], titulo=benefit["titulo"],
                url=benefit["url"], versao=benefit["versao"], ativa=True,
            )
        }
        commercial = funnel["commercial"]
        self.users = {
            commercial["external_subject"]: AppUserRecord(
                id=uuid4(), external_subject=commercial["external_subject"],
                nome=commercial["nome"], role="comercial", ativa=True,
            )
        }
        self.campaign_id = uuid4()
        self.post_id = uuid4()
        self.campaigns = {"campanha-outubro": self.campaign_id, "post-123": self.campaign_id}
        self.posts = {"post-123": self.post_id}
        self.capture_requests: dict[str, dict[str, Any]] = {}
        self.leads: dict[str, dict[str, Any]] = {}
        self.consent_logs: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []
        self.privacy_requests: list[dict[str, Any]] = []
        self.privacy_audit: list[dict[str, Any]] = []
        self.tombstones: dict[str, dict[str, Any]] = {}
        self.users["demo-privacidade"] = AppUserRecord(
            id=uuid4(), external_subject="demo-privacidade", nome="Privacidade",
            role="privacidade", ativa=True,
        )

    @contextmanager
    def transaction(self) -> Iterator["FakeRepository"]:
        yield self

    @contextmanager
    def read(self) -> Iterator["FakeRepository"]:
        yield self

    def get_landing_page(self, slug: str):
        return self.landing_pages.get(slug)

    def get_consent_version(self, versao: str):
        return self.consents.get(versao)

    def get_service_type(self, slug: str):
        return self.services.get(slug)

    def get_benefit(self, slug: str):
        return self.benefits.get(slug)

    def get_app_user(self, external_subject: str):
        return self.users.get(external_subject)

    def find_attribution_target(self, slug: str) -> tuple[UUID | None, UUID | None]:
        if slug in self.posts:
            return self.campaigns.get(slug), self.posts[slug]
        if slug in self.campaigns:
            return self.campaigns[slug], None
        return None, None

    def get_capture_request(self, key: str) -> CaptureRequestRecord | None:
        row = self.capture_requests.get(key)
        return CaptureRequestRecord(**row) if row else None

    def begin_capture_request(
        self, key: str, fingerprint: str, expires_at: datetime
    ) -> tuple[CaptureRequestRecord, bool]:
        existing = self.capture_requests.get(key)
        if not existing:
            row = {
                "id": uuid4(), "chave_idempotencia": key, "fingerprint": fingerprint,
                "status": "em_processo", "lead_id": None, "resposta": None,
                "expira_em": expires_at,
            }
            self.capture_requests[key] = row
            return CaptureRequestRecord(**row), True
        if existing["expira_em"] <= datetime.now(timezone.utc):
            existing.update({
                "fingerprint": fingerprint, "status": "em_processo", "lead_id": None,
                "resposta": None, "expira_em": expires_at,
            })
            return CaptureRequestRecord(**existing), True
        return CaptureRequestRecord(**existing), False

    def fail_capture_request(self, key: str) -> None:
        row = self.capture_requests.get(key)
        if row and row["status"] == "em_processo":
            row["status"] = "falha"

    def finish_capture_request(
        self, key: str, status: str, lead_id: UUID | None, response: dict[str, Any]
    ) -> None:
        self.capture_requests[key].update({
            "status": status, "lead_id": lead_id, "resposta": response,
        })

    def upsert_lead(self, data: dict[str, Any]) -> tuple[UUID, bool]:
        key = data["dedup_scope_key"]
        if key in self.leads:
            return self.leads[key]["id"], False
        lead = {**data, "id": uuid4()}
        self.leads[key] = lead
        return lead["id"], True

    def has_consent(self, lead_id: UUID, consent_version_id: UUID, finalidades: list[str]) -> bool:
        return any(
            item["lead_id"] == lead_id
            and item["consent_version_id"] == consent_version_id
            and item.get("revogado_em") is None
            and set(finalidades).issubset(set(item["finalidades"]))
            for item in self.consent_logs
        )

    def revoked_purposes(self, lead_id: UUID, consent_version_id: UUID) -> set[str]:
        return {
            str(item)
            for row in self.consent_logs
            if row["lead_id"] == lead_id
            and row["consent_version_id"] == consent_version_id
            and row.get("revogado_em") is not None
            for item in row["finalidades"]
        }

    def add_consent_log(
        self, lead_id: UUID, consent_version_id: UUID, finalidades: list[str], aceito_em: datetime
    ) -> None:
        self.consent_logs.append({
            "lead_id": lead_id, "consent_version_id": consent_version_id,
            "finalidades": finalidades, "aceito_em": aceito_em, "revogado_em": None,
        })

    def insert_event(self, event) -> UUID:
        if event.chave_idempotencia and any(
            item.get("chave_idempotencia") == event.chave_idempotencia for item in self.events
        ):
            raise ValueError("chave_idempotencia duplicada")
        event_id = uuid4()
        self.events.append({"id": event_id, **event.__dict__})
        return event_id

    def get_event_by_key(self, key: str) -> dict[str, Any] | None:
        for item in self.events:
            if item.get("chave_idempotencia") == key:
                return {"id": item["id"], "fingerprint": item.get("fingerprint")}
        return None

    def has_form_start(self, visit_id: UUID, landing_page_id: UUID) -> bool:
        return any(
            item["tipo"] == "form_start"
            and item.get("visit_id") == visit_id
            and item.get("landing_page_id") == landing_page_id
            for item in self.events
        )

    def queue_notification(self, lead_id: UUID, responsavel_id: UUID | None) -> UUID:
        notification_id = uuid4()
        self.notifications.append({
            "id": notification_id, "lead_id": lead_id,
            "responsavel_id": responsavel_id, "status": "pendente",
        })
        return notification_id

    def get_privacy_lead(self, lead_id: UUID) -> dict[str, Any] | None:
        for lead in self.leads.values():
            if lead["id"] == lead_id:
                return {
                    key: lead.get(key)
                    for key in ("id", "nome", "email", "email_key", "phone_e164", "empresa", "visit_id")
                }
        return None

    def list_leads_for_tombstone_scan(self) -> list[dict[str, Any]]:
        return [
            {"id": lead["id"], "email_key": lead.get("email_key"),
             "phone_e164": lead.get("phone_e164")}
            for lead in self.leads.values()
        ]

    def insert_privacy_request(
        self, lead_id: UUID | None, tipo: str, responsavel_id: UUID, titular_hash: str | None
    ) -> UUID:
        request_id = uuid4()
        self.privacy_requests.append({
            "id": request_id, "lead_id": lead_id, "tipo": tipo, "status": "em_andamento",
            "recebido_em": datetime.now(timezone.utc), "concluido_em": None,
            "responsavel_id": responsavel_id, "titular_hash": titular_hash, "resultado": None,
        })
        return request_id

    def complete_privacy_request(
        self, request_id: UUID, resultado: str, status: str = "concluido"
    ) -> None:
        row = next(item for item in self.privacy_requests if item["id"] == request_id)
        row.update({"status": status, "resultado": resultado,
                    "concluido_em": datetime.now(timezone.utc)})

    def list_privacy_requests(
        self, lead_id: UUID | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        rows = [
            {key: value for key, value in item.items() if key in {
                "id", "lead_id", "tipo", "status", "recebido_em", "concluido_em",
                "titular_hash", "resultado",
            }}
            for item in self.privacy_requests
            if lead_id is None or item["lead_id"] == lead_id
        ]
        return rows[:limit]

    def get_privacy_request(self, request_id: UUID) -> dict[str, Any] | None:
        return next((item for item in self.privacy_requests if item["id"] == request_id), None)

    def revoke_consent(
        self, lead_id: UUID, finalidades: list[str], revoked_at: datetime
    ) -> list[str]:
        requested = set(finalidades)
        revoked: set[str] = set()
        for item in self.consent_logs:
            if item["lead_id"] != lead_id or item.get("revogado_em") is not None:
                continue
            current = set(item["finalidades"])
            matched = current & requested
            if not matched:
                continue
            revoked.update(matched)
            remaining = sorted(current - matched)
            if remaining:
                self.consent_logs.append({
                    "lead_id": lead_id,
                    "consent_version_id": item["consent_version_id"],
                    "finalidades": remaining,
                    "aceito_em": item["aceito_em"],
                    "revogado_em": None,
                })
            item["revogado_em"] = revoked_at
        return sorted(revoked)

    def get_consent_logs(self, lead_id: UUID) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in item.items() if key in {
                "finalidades", "aceito_em", "revogado_em", "origem_minimizada",
            }}
            for item in self.consent_logs if item["lead_id"] == lead_id
        ]

    def get_lead_events(self, lead_id: UUID) -> list[dict[str, Any]]:
        return [dict(item) for item in self.events if item.get("lead_id") == lead_id]

    def correct_lead(self, lead_id: UUID, fields: dict[str, Any]) -> bool:
        for lead in self.leads.values():
            if lead["id"] == lead_id:
                lead.update(fields)
                return True
        return False

    def insert_privacy_audit(
        self, acao: str, ator_subject: str, ator_user_id: UUID | None,
        titular_hash: str | None, lead_id: UUID | None,
        privacy_request_id: UUID | None, detalhes: dict[str, Any] | None = None,
    ) -> None:
        self.privacy_audit.append({
            "id": uuid4(), "ocorrido_em": datetime.now(timezone.utc), "acao": acao,
            "ator_subject": ator_subject, "ator_user_id": ator_user_id,
            "titular_hash": titular_hash, "lead_id": lead_id,
            "privacy_request_id": privacy_request_id, "detalhes": detalhes or {},
        })

    def list_privacy_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return [dict(item) for item in self.privacy_audit[:limit]]

    def eliminate_lead(
        self, lead_id: UUID, titular_hash: str, privacy_request_id: UUID | None,
        actor_subject: str, actor_user_id: UUID | None, reason: str,
        reapplied: bool = False,
    ) -> dict[str, int]:
        lead = self.get_privacy_lead(lead_id)
        if not lead:
            raise LookupError("lead_nao_encontrado")
        visit_id = lead.get("visit_id")
        for item in self.privacy_requests:
            if item["lead_id"] == lead_id:
                item.update({
                    "lead_id": None, "titular_hash": titular_hash, "status": "concluido",
                    "resultado": "ELIMINADO", "concluido_em": datetime.now(timezone.utc),
                })
        self.events = [
            item for item in self.events
            if item.get("lead_id") != lead_id and item.get("visit_id") != visit_id
        ]
        self.consent_logs = [
            item for item in self.consent_logs if item["lead_id"] != lead_id
        ]
        self.notifications = [
            item for item in self.notifications if item["lead_id"] != lead_id
        ]
        self.capture_requests = {
            key: item for key, item in self.capture_requests.items()
            if item.get("lead_id") != lead_id
        }
        for key, item in list(self.leads.items()):
            if item["id"] == lead_id:
                del self.leads[key]
        self.tombstones[titular_hash] = {
            "titular_hash": titular_hash, "eliminado_em": datetime.now(timezone.utc),
            "motivo": reason, "privacy_request_id": privacy_request_id,
            "reaplicado_em": datetime.now(timezone.utc) if reapplied else None,
        }
        self.insert_privacy_audit(
            "BACKUP_RESTAURADO_REAPLICADO" if reapplied else "LEAD_ELIMINADO",
            actor_subject, actor_user_id, titular_hash, lead_id, privacy_request_id,
            {"motivo": reason},
        )
        return {"lead": 1}

    def get_tombstone(self, titular_hash: str) -> dict[str, Any] | None:
        return dict(self.tombstones[titular_hash]) if titular_hash in self.tombstones else None

    def get_public_config(self) -> dict[str, Any]:
        return {
            "settings": {
                key: item["value"] for key, item in self.settings.funnel["settings"].items()
            },
            "landing_pages": [
                {"slug": item["slug"], "variante": item["variante"],
                 "headline": item["headline"], "cta": item["cta"]}
                for item in self.settings.funnel["landing_pages"]
            ],
            "service_types": [
                {"slug": item["slug"], "label": item["label"]}
                for item in self.settings.funnel["service_types"]
            ],
            "consent": {
                "version": self.settings.funnel["consent"]["versao"],
                "text": self.settings.funnel["consent"]["texto"],
                "purposes": {
                    "obrigatorias": self.settings.funnel["consent"]["finalidades_obrigatorias"],
                    "opcionais": self.settings.funnel["consent"]["finalidades_opcionais"],
                },
                "privacy_url": self.settings.funnel["consent"]["url_politica"],
            },
            "benefit": {
                "url": self.settings.funnel["benefit"]["url"],
                "versao": self.settings.funnel["benefit"]["versao"],
                "version": self.settings.funnel["benefit"]["versao"],
                "title": self.settings.funnel["benefit"]["titulo"],
            },
        }

    def get_due_notifications(self, limit: int) -> list[dict[str, Any]]:
        return [dict(item) for item in self.notifications if item["status"] == "pendente"][:limit]

    def get_lead_contact(self, lead_id: UUID) -> dict[str, Any] | None:
        lead = next((item for item in self.leads.values() if item["id"] == lead_id), None)
        if not lead:
            return None
        return {
            "id": lead_id, "nome": lead["nome"], "email": lead["email"],
            "phone_e164": lead["phone_e164"], "segmento": lead["segmento"],
            "porte_equipe": lead["porte_equipe"],
            "service_type_slug": lead.get("service_type_slug") or str(lead.get("service_type_id") or ""),
        }

    def get_notification_owner(self, notification_id, fallback_subject, fallback_name):
        return {"owner_subject": fallback_subject, "owner_name": fallback_name}

    def schedule_notification(self, notification_id: UUID, when: datetime) -> None:
        item = next(row for row in self.notifications if row["id"] == notification_id)
        item.update({"status": "agendada", "enviar_apos": when})

    def mark_notification(self, notification_id, status, sent_at, error_summary) -> None:
        item = next(row for row in self.notifications if row["id"] == notification_id)
        item.update({
            "status": status, "enviado_em": sent_at, "erro_resumo": error_summary,
            "tentativas": item.get("tentativas", 0) + 1,
        })
