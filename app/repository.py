from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterator
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@dataclass(frozen=True)
class LandingPageRecord:
    id: UUID
    slug: str
    variante: str
    headline: str
    cta: str
    status: str


@dataclass(frozen=True)
class ConsentVersionRecord:
    id: UUID
    versao: str
    texto: str
    finalidades: dict[str, Any]
    url_politica: str
    ativa: bool


@dataclass(frozen=True)
class ServiceTypeRecord:
    id: UUID
    slug: str
    rotulo: str
    ativa: bool


@dataclass(frozen=True)
class BenefitRecord:
    id: UUID
    slug: str
    titulo: str
    url: str
    versao: str
    ativa: bool


@dataclass(frozen=True)
class AppUserRecord:
    id: UUID
    external_subject: str
    nome: str
    role: str
    ativa: bool


@dataclass(frozen=True)
class CaptureRequestRecord:
    id: UUID
    chave_idempotencia: str
    fingerprint: str
    status: str
    lead_id: UUID | None
    resposta: dict[str, Any] | None
    expira_em: datetime


@dataclass(frozen=True)
class EventRecord:
    tipo: str
    ocorrido_em: datetime
    origem: str
    lead_id: UUID | None = None
    visit_id: UUID | None = None
    capture_request_id: UUID | None = None
    campaign_id: UUID | None = None
    post_id: UUID | None = None
    landing_page_id: UUID | None = None
    utm_source: str | None = None
    utm_medium: str | None = None
    utm_campaign: str | None = None
    utm_content: str | None = None
    segmento: str | None = None
    tipo_servico: str | None = None
    propriedades: dict[str, Any] | None = None
    chave_idempotencia: str | None = None
    fingerprint: str | None = None
    ator_tipo: str | None = None
    ator_id: UUID | None = None


class SqlRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def get_landing_page(self, slug: str) -> LandingPageRecord | None:
        row = self.conn.execute(
            "SELECT * FROM landing_page WHERE slug = %s AND status = 'ativa'", (slug,)
        ).fetchone()
        if not row:
            return None
        return LandingPageRecord(
            id=row["id"], slug=row["slug"], variante=row["variante"],
            headline=row["headline"], cta=row["cta"], status=row["status"],
        )

    def get_consent_version(self, versao: str) -> ConsentVersionRecord | None:
        row = self.conn.execute(
            "SELECT * FROM consent_version WHERE versao = %s AND ativa = true", (versao,)
        ).fetchone()
        if not row:
            return None
        return ConsentVersionRecord(
            id=row["id"], versao=row["versao"], texto=row["texto"],
            finalidades=row["finalidades"], url_politica=row["url_politica"], ativa=row["ativa"],
        )

    def get_service_type(self, slug: str) -> ServiceTypeRecord | None:
        row = self.conn.execute(
            "SELECT * FROM service_type WHERE slug = %s AND ativa = true", (slug,)
        ).fetchone()
        if not row:
            return None
        return ServiceTypeRecord(id=row["id"], slug=row["slug"], rotulo=row["rotulo"], ativa=row["ativa"])

    def get_benefit(self, slug: str) -> BenefitRecord | None:
        row = self.conn.execute(
            """
            SELECT * FROM benefit_asset
            WHERE slug = %s AND ativa = true
            ORDER BY created_at DESC LIMIT 1
            """,
            (slug,),
        ).fetchone()
        if not row:
            return None
        return BenefitRecord(
            id=row["id"], slug=row["slug"], titulo=row["titulo"],
            url=row["url"], versao=row["versao"], ativa=row["ativa"],
        )

    def get_app_user(self, external_subject: str) -> AppUserRecord | None:
        row = self.conn.execute(
            "SELECT * FROM app_user WHERE external_subject = %s AND ativa = true", (external_subject,)
        ).fetchone()
        if not row:
            return None
        return AppUserRecord(
            id=row["id"], external_subject=row["external_subject"],
            nome=row["nome"], role=row["role"], ativa=row["ativa"],
        )

    def find_attribution_target(self, slug: str) -> tuple[UUID | None, UUID | None]:
        row = self.conn.execute(
            """
            SELECT c.id AS campaign_id, NULL::uuid AS post_id
            FROM campaign c
            WHERE c.slug = %s
            UNION ALL
            SELECT p.campaign_id AS campaign_id, p.id AS post_id
            FROM instagram_post p
            WHERE p.shortcode = %s
            LIMIT 1
            """,
            (slug, slug),
        ).fetchone()
        if not row:
            return None, None
        return row["campaign_id"], row["post_id"]

    def get_capture_request(self, key: str) -> CaptureRequestRecord | None:
        row = self.conn.execute(
            "SELECT * FROM capture_request WHERE chave_idempotencia = %s", (key,)
        ).fetchone()
        return self._capture_request(row) if row else None

    def begin_capture_request(
        self, key: str, fingerprint: str, expires_at: datetime
    ) -> tuple[CaptureRequestRecord, bool]:
        row = self.conn.execute(
            """
            INSERT INTO capture_request (chave_idempotencia, fingerprint, status, expira_em)
            VALUES (%s, %s, 'em_processo', %s)
            ON CONFLICT (chave_idempotencia) DO NOTHING
            RETURNING *
            """,
            (key, fingerprint, expires_at),
        ).fetchone()
        if row:
            return self._capture_request(row), True

        row = self.conn.execute(
            "SELECT * FROM capture_request WHERE chave_idempotencia = %s FOR UPDATE", (key,)
        ).fetchone()
        if row["expira_em"] <= datetime.now(timezone.utc):
            row = self.conn.execute(
                """
                UPDATE capture_request
                SET fingerprint = %s,
                    status = 'em_processo',
                    lead_id = NULL,
                    resposta = NULL,
                    concluido_em = NULL,
                    expira_em = %s
                WHERE chave_idempotencia = %s
                RETURNING *
                """,
                (fingerprint, expires_at, key),
            ).fetchone()
            return self._capture_request(row), True
        return self._capture_request(row), False

    def fail_capture_request(self, key: str) -> None:
        self.conn.execute(
            """
            UPDATE capture_request SET status = 'falha'
            WHERE chave_idempotencia = %s AND status = 'em_processo'
            """,
            (key,),
        )

    def finish_capture_request(
        self,
        key: str,
        status: str,
        lead_id: UUID | None,
        response: dict[str, Any],
    ) -> None:
        self.conn.execute(
            """
            UPDATE capture_request
            SET status = %s, lead_id = %s, resposta = %s::jsonb, concluido_em = now()
            WHERE chave_idempotencia = %s
            """,
            (status, lead_id, Jsonb(response), key),
        )

    def upsert_lead(self, data: dict[str, Any]) -> tuple[UUID, bool]:
        row = self.conn.execute(
            """
            INSERT INTO lead (
              nome, email, email_key, phone_e164, empresa, segmento, service_type_id,
              porte_equipe, campaign_id, post_id, landing_page_id, responsavel_id,
              visit_id, dedup_scope_key
            ) VALUES (
              %(nome)s, %(email)s, %(email_key)s, %(phone_e164)s, %(empresa)s,
              %(segmento)s, %(service_type_id)s, %(porte_equipe)s, %(campaign_id)s,
              %(post_id)s, %(landing_page_id)s, %(responsavel_id)s, %(visit_id)s,
              %(dedup_scope_key)s
            )
            ON CONFLICT (dedup_scope_key) DO UPDATE SET dedup_scope_key = EXCLUDED.dedup_scope_key
            RETURNING id, (xmax = 0) AS criado
            """,
            data,
        ).fetchone()
        return row["id"], bool(row["criado"])

    def has_consent(self, lead_id: UUID, consent_version_id: UUID, finalidades: list[str]) -> bool:
        row = self.conn.execute(
            """
            SELECT COALESCE(bool_and(EXISTS (
              SELECT 1 FROM consent_log c
              WHERE c.lead_id = %s
                AND c.consent_version_id = %s
                AND c.revogado_em IS NULL
                AND c.finalidades ? requested.finalidade
            )), true) AS valido
            FROM jsonb_array_elements_text(%s::jsonb) AS requested(finalidade)
            """,
            (lead_id, consent_version_id, Jsonb(finalidades)),
        ).fetchone()
        return bool(row["valido"])

    def revoked_purposes(self, lead_id: UUID, consent_version_id: UUID) -> set[str]:
        rows = self.conn.execute(
            """
            SELECT finalidades FROM consent_log
            WHERE lead_id = %s AND consent_version_id = %s AND revogado_em IS NOT NULL
            """,
            (lead_id, consent_version_id),
        ).fetchall()
        return {
            str(item)
            for row in rows
            for item in (row["finalidades"] or [])
        }

    def add_consent_log(
        self, lead_id: UUID, consent_version_id: UUID, finalidades: list[str], aceito_em: datetime
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO consent_log (lead_id, consent_version_id, finalidades, aceito_em, origem_minimizada)
            VALUES (%s, %s, %s::jsonb, %s, 'landing')
            """,
            (lead_id, consent_version_id, Jsonb(finalidades), aceito_em),
        )

    def insert_event(self, event: EventRecord) -> UUID:
        row = self.conn.execute(
            """
            INSERT INTO event (
              tipo, ocorrido_em, recebido_em, origem, ator_tipo, ator_id, lead_id,
              visit_id, capture_request_id, campaign_id, post_id, landing_page_id,
              utm_source, utm_medium, utm_campaign, utm_content, segmento,
              tipo_servico, propriedades, chave_idempotencia, fingerprint
            ) VALUES (
              %(tipo)s, %(ocorrido_em)s, now(), %(origem)s, %(ator_tipo)s, %(ator_id)s,
              %(lead_id)s, %(visit_id)s, %(capture_request_id)s, %(campaign_id)s,
              %(post_id)s, %(landing_page_id)s, %(utm_source)s, %(utm_medium)s,
              %(utm_campaign)s, %(utm_content)s, %(segmento)s, %(tipo_servico)s,
              %(propriedades)s::jsonb, %(chave_idempotencia)s, %(fingerprint)s
            )
            RETURNING id
            """,
            {
                "tipo": event.tipo,
                "ocorrido_em": event.ocorrido_em,
                "origem": event.origem,
                "ator_tipo": event.ator_tipo,
                "ator_id": event.ator_id,
                "lead_id": event.lead_id,
                "visit_id": event.visit_id,
                "capture_request_id": event.capture_request_id,
                "campaign_id": event.campaign_id,
                "post_id": event.post_id,
                "landing_page_id": event.landing_page_id,
                "utm_source": event.utm_source,
                "utm_medium": event.utm_medium,
                "utm_campaign": event.utm_campaign,
                "utm_content": event.utm_content,
                "segmento": event.segmento,
                "tipo_servico": event.tipo_servico,
                "propriedades": Jsonb(event.propriedades or {}),
                "chave_idempotencia": event.chave_idempotencia,
                "fingerprint": event.fingerprint,
            },
        ).fetchone()
        return row["id"]

    def get_event_by_key(self, key: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT id, fingerprint FROM event WHERE chave_idempotencia = %s", (key,)
        ).fetchone()
        return dict(row) if row else None

    def has_form_start(self, visit_id: UUID, landing_page_id: UUID) -> bool:
        row = self.conn.execute(
            """
            SELECT 1 FROM event
            WHERE tipo = 'form_start' AND visit_id = %s AND landing_page_id = %s
            LIMIT 1
            """,
            (visit_id, landing_page_id),
        ).fetchone()
        return bool(row)

    def queue_notification(self, lead_id: UUID, responsavel_id: UUID | None) -> UUID:
        row = self.conn.execute(
            """
            INSERT INTO commercial_notification (lead_id, responsavel_id, status)
            VALUES (%s, %s, 'pendente')
            RETURNING id
            """,
            (lead_id, responsavel_id),
        ).fetchone()
        return row["id"]

    def get_public_config(self) -> dict[str, Any]:
        settings = {
            row["chave"]: row["valor"]
            for row in self.conn.execute("SELECT chave, valor FROM app_setting").fetchall()
        }
        landing_pages = [
            {
                "slug": row["slug"], "variante": row["variante"],
                "headline": row["headline"], "cta": row["cta"],
            }
            for row in self.conn.execute(
                "SELECT slug, variante, headline, cta FROM landing_page WHERE status = 'ativa'"
            ).fetchall()
        ]
        service_types = [
            {"slug": row["slug"], "label": row["rotulo"]}
            for row in self.conn.execute(
                "SELECT slug, rotulo FROM service_type WHERE ativa = true ORDER BY slug"
            ).fetchall()
        ]
        consent_row = self.conn.execute(
            """
            SELECT versao, texto, finalidades, url_politica FROM consent_version
            WHERE ativa = true ORDER BY publicada_em DESC LIMIT 1
            """
        ).fetchone()
        benefit_row = self.conn.execute(
            """
            SELECT url, versao, titulo FROM benefit_asset
            WHERE ativa = true ORDER BY created_at DESC LIMIT 1
            """
        ).fetchone()
        return {
            "settings": settings,
            "landing_pages": landing_pages,
            "service_types": service_types,
            "consent": {
                "version": consent_row["versao"],
                "text": consent_row["texto"],
                "purposes": consent_row["finalidades"],
                "privacy_url": consent_row["url_politica"],
            } if consent_row else None,
            "benefit": {
                "url": benefit_row["url"],
                "version": benefit_row["versao"],
                "title": benefit_row["titulo"],
            } if benefit_row else None,
        }

    def get_due_notifications(self, limit: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, lead_id, status, tentativas FROM commercial_notification
            WHERE status IN ('pendente', 'agendada')
              AND (enviar_apos IS NULL OR enviar_apos <= now())
            ORDER BY created_at LIMIT %s
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_lead_contact(self, lead_id: UUID) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT l.id, l.nome, l.email, l.phone_e164, l.segmento, l.porte_equipe,
                   st.slug AS service_type_slug
            FROM lead l
            JOIN service_type st ON st.id = l.service_type_id
            WHERE l.id = %s
            """,
            (lead_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_notification_owner(
        self, notification_id: UUID, fallback_subject: str, fallback_name: str
    ) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT coalesce(u.external_subject, %s) AS owner_subject,
                   coalesce(u.nome, %s) AS owner_name
            FROM commercial_notification n
            LEFT JOIN app_user u ON u.id = n.responsavel_id
            WHERE n.id = %s
            """,
            (fallback_subject, fallback_name, notification_id),
        ).fetchone()
        return dict(row) if row else None

    def schedule_notification(self, notification_id: UUID, when: datetime) -> None:
        self.conn.execute(
            """
            UPDATE commercial_notification
            SET status = 'agendada', enviar_apos = %s
            WHERE id = %s AND status IN ('pendente', 'agendada')
            """,
            (when, notification_id),
        )

    def mark_notification(
        self,
        notification_id: UUID,
        status: str,
        sent_at: datetime | None,
        error_summary: str | None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE commercial_notification
            SET status = %s, enviado_em = %s, erro_resumo = %s, tentativas = tentativas + 1
            WHERE id = %s
            """,
            (status, sent_at, error_summary, notification_id),
        )

    def get_privacy_lead(self, lead_id: UUID) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT id, nome, email, email_key, phone_e164, empresa, visit_id, created_at
            FROM lead WHERE id = %s
            """,
            (lead_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_leads_for_tombstone_scan(self) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.conn.execute(
                "SELECT id, email_key, phone_e164 FROM lead"
            ).fetchall()
        ]

    def insert_privacy_request(
        self,
        lead_id: UUID | None,
        tipo: str,
        responsavel_id: UUID,
        titular_hash: str | None,
    ) -> UUID:
        row = self.conn.execute(
            """
            INSERT INTO privacy_request
              (lead_id, tipo, status, recebido_em, responsavel_id, titular_hash, notas)
            VALUES (%s, %s, 'em_andamento', now(), %s, %s, NULL)
            RETURNING id
            """,
            (lead_id, tipo, responsavel_id, titular_hash),
        ).fetchone()
        return row["id"]

    def complete_privacy_request(
        self, request_id: UUID, resultado: str, status: str = "concluido"
    ) -> None:
        self.conn.execute(
            """
            UPDATE privacy_request
            SET status = %s, resultado = %s, concluido_em = now(), notas = NULL
            WHERE id = %s
            """,
            (status, resultado, request_id),
        )

    def list_privacy_requests(
        self, lead_id: UUID | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if lead_id:
            rows = self.conn.execute(
                """
                SELECT id, lead_id, tipo, status, recebido_em, concluido_em, titular_hash, resultado
                FROM privacy_request WHERE lead_id = %s
                ORDER BY recebido_em DESC LIMIT %s
                """,
                (lead_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT id, lead_id, tipo, status, recebido_em, concluido_em, titular_hash, resultado
                FROM privacy_request ORDER BY recebido_em DESC LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_privacy_request(self, request_id: UUID) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT id, lead_id, tipo, status, recebido_em, concluido_em, titular_hash, resultado
            FROM privacy_request WHERE id = %s
            """,
            (request_id,),
        ).fetchone()
        return dict(row) if row else None

    def revoke_consent(
        self, lead_id: UUID, finalidades: list[str], revoked_at: datetime
    ) -> list[str]:
        rows = self.conn.execute(
            """
            SELECT id, finalidades, aceito_em
            FROM consent_log
            WHERE lead_id = %s AND revogado_em IS NULL
            """,
            (lead_id,),
        ).fetchall()
        requested = set(finalidades)
        revoked: set[str] = set()
        for row in rows:
            current = {str(item) for item in (row["finalidades"] or [])}
            matched = current & requested
            if not matched:
                continue
            revoked.update(matched)
            remaining = sorted(current - matched)
            if remaining:
                self.conn.execute(
                    """
                    INSERT INTO consent_log
                      (lead_id, consent_version_id, finalidades, aceito_em, origem_minimizada)
                    SELECT lead_id, consent_version_id, %s::jsonb, aceito_em, 'revogacao'
                    FROM consent_log WHERE id = %s
                    """,
                    (Jsonb(remaining), row["id"]),
                )
            self.conn.execute(
                "UPDATE consent_log SET revogado_em = %s WHERE id = %s",
                (revoked_at, row["id"]),
            )
        return sorted(revoked)

    def get_consent_logs(self, lead_id: UUID) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT finalidades, aceito_em, revogado_em, origem_minimizada
            FROM consent_log WHERE lead_id = %s ORDER BY aceito_em DESC
            """,
            (lead_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_lead_events(self, lead_id: UUID) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT tipo, ocorrido_em, origem, utm_source, utm_medium, utm_campaign, utm_content,
                   segmento, tipo_servico, propriedades
            FROM event WHERE lead_id = %s ORDER BY ocorrido_em DESC
            """,
            (lead_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def correct_lead(self, lead_id: UUID, fields: dict[str, Any]) -> bool:
        allowed = {"nome", "email", "email_key", "phone_e164", "empresa"}
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return False
        assignments = ", ".join(f"{key} = %({key})s" for key in sorted(updates))
        params = dict(updates)
        params["lead_id"] = lead_id
        row = self.conn.execute(
            f"UPDATE lead SET {assignments} WHERE id = %(lead_id)s RETURNING id", params
        ).fetchone()
        return bool(row)

    def insert_privacy_audit(
        self,
        acao: str,
        ator_subject: str,
        ator_user_id: UUID,
        titular_hash: str | None,
        lead_id: UUID | None,
        privacy_request_id: UUID | None,
        detalhes: dict[str, Any] | None = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO privacy_audit_log
              (acao, ator_subject, ator_user_id, titular_hash, lead_id, privacy_request_id, detalhes)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                acao,
                ator_subject,
                ator_user_id,
                titular_hash,
                lead_id,
                privacy_request_id,
                Jsonb(detalhes or {}),
            ),
        )

    def list_privacy_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, ocorrido_em, acao, ator_subject, titular_hash, lead_id,
                   privacy_request_id, detalhes
            FROM privacy_audit_log ORDER BY ocorrido_em DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def eliminate_lead(
        self,
        lead_id: UUID,
        titular_hash: str,
        privacy_request_id: UUID | None,
        actor_subject: str,
        actor_user_id: UUID,
        reason: str,
        reapplied: bool = False,
    ) -> dict[str, int]:
        lead = self.get_privacy_lead(lead_id)
        if not lead:
            raise LookupError("lead_nao_encontrado")
        visit_id = lead["visit_id"]
        self.conn.execute(
            """
            UPDATE privacy_request
            SET lead_id = NULL, titular_hash = %s, status = 'concluido',
                resultado = 'ELIMINADO', concluido_em = now(), notas = NULL
            WHERE lead_id = %s
            """,
            (titular_hash, lead_id),
        )
        self.conn.execute(
            """
            DELETE FROM reminder WHERE maintenance_rule_id IN (
              SELECT id FROM maintenance_rule WHERE lead_id = %s
            )
            """,
            (lead_id,),
        )
        self.conn.execute("DELETE FROM maintenance_rule WHERE lead_id = %s", (lead_id,))
        self.conn.execute("DELETE FROM service_order WHERE lead_id = %s", (lead_id,))
        self.conn.execute(
            "DELETE FROM maintenance_config WHERE professional_id = %s", (lead_id,)
        )
        self.conn.execute("DELETE FROM opportunity WHERE lead_id = %s", (lead_id,))
        self.conn.execute("DELETE FROM commercial_notification WHERE lead_id = %s", (lead_id,))
        self.conn.execute(
            """
            DELETE FROM event
            WHERE lead_id = %s
               OR visit_id = %s
               OR capture_request_id IN (SELECT id FROM capture_request WHERE lead_id = %s)
            """,
            (lead_id, visit_id, lead_id),
        )
        self.conn.execute("DELETE FROM capture_request WHERE lead_id = %s", (lead_id,))
        self.conn.execute("DELETE FROM consent_log WHERE lead_id = %s", (lead_id,))
        self.conn.execute("DELETE FROM lead WHERE id = %s", (lead_id,))
        if reapplied:
            self.conn.execute(
                """
                INSERT INTO privacy_tombstone
                  (titular_hash, eliminado_em, motivo, privacy_request_id, reaplicado_em)
                VALUES (%s, now(), %s, %s, now())
                ON CONFLICT (titular_hash) DO UPDATE SET reaplicado_em = now()
                """,
                (titular_hash, reason, privacy_request_id),
            )
            acao = "BACKUP_RESTAURADO_REAPLICADO"
        else:
            self.conn.execute(
                """
                INSERT INTO privacy_tombstone (titular_hash, eliminado_em, motivo, privacy_request_id)
                VALUES (%s, now(), %s, %s)
                ON CONFLICT (titular_hash) DO UPDATE SET
                  eliminado_em = EXCLUDED.eliminado_em,
                  motivo = EXCLUDED.motivo,
                  privacy_request_id = EXCLUDED.privacy_request_id,
                  reaplicado_em = NULL
                """,
                (titular_hash, reason, privacy_request_id),
            )
            acao = "LEAD_ELIMINADO"
        self.insert_privacy_audit(
            acao,
            actor_subject,
            actor_user_id,
            titular_hash,
            lead_id,
            privacy_request_id,
            {"motivo": reason},
        )
        return {"lead": 1}

    def get_tombstone(self, titular_hash: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT titular_hash, eliminado_em, motivo, privacy_request_id, reaplicado_em
            FROM privacy_tombstone WHERE titular_hash = %s
            """,
            (titular_hash,),
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _capture_request(row: dict[str, Any]) -> CaptureRequestRecord:
        return CaptureRequestRecord(
            id=row["id"],
            chave_idempotencia=row["chave_idempotencia"],
            fingerprint=row["fingerprint"],
            status=row["status"],
            lead_id=row["lead_id"],
            resposta=row["resposta"],
            expira_em=row["expira_em"],
        )


class PostgresRepository:
    def __init__(self, dsn: str | None) -> None:
        if not dsn:
            raise RuntimeError("DATABASE_URL nao configurado.")
        self.dsn = dsn

    @contextmanager
    def transaction(self) -> Iterator[SqlRepository]:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            with conn.transaction():
                yield SqlRepository(conn)

    @contextmanager
    def read(self) -> Iterator[SqlRepository]:
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            yield SqlRepository(conn)
