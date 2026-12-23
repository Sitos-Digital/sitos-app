from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.attribution import fingerprint_payload
from app.dashboard import DashboardDataset, DashboardFilters, VIEWS, _end_of_day
from app.errors import ApiError, validation_error
from app.repository import EventRecord, PostgresRepository
from app.schemas import DashboardEventIn, InstagramMetricIn


class DashboardRepository:
    def __init__(self, repository: PostgresRepository) -> None:
        self.repository = repository

    @staticmethod
    def _scope(filters: DashboardFilters, principal: Any, view: str) -> DashboardFilters:
        if view not in VIEWS:
            raise ApiError(404, "UNKNOWN_VIEW", "Visão desconhecida.")
        if getattr(principal, "role", None) == "comercial":
            requested = str(filters.responsavel_id or "")
            own = str(getattr(principal, "user_id", ""))
            if requested and requested != own:
                raise ApiError(403, "FORBIDDEN_SCOPE", "Responsável comercial só acessa seus próprios leads.")
            return replace(filters, responsavel_id=own)
        return filters

    def load(self, view: str, filters: DashboardFilters, principal: Any) -> DashboardDataset:
        filters = self._scope(filters, principal, view)
        include_pii = view == "leads-vendas" and getattr(principal, "role", None) in {"admin", "comercial"}
        base_params: dict[str, Any] = {
            "start": filters.start,
            "end": filters.end,
            "horizon": filters.horizon,
            "tz": filters.business_tz,
            "collected_end": _end_of_day(filters.end, filters.business_tz),
        }

        def slug_filters(alias_campaign: str, alias_post: str, alias_landing: str) -> tuple[list[str], dict[str, Any]]:
            clauses: list[str] = []
            params: dict[str, Any] = {}
            if filters.campaign_slug:
                clauses.append(f"{alias_campaign} = %(campaign_slug)s")
                params["campaign_slug"] = filters.campaign_slug
            if filters.post_shortcode:
                clauses.append(f"{alias_post} = %(post_shortcode)s")
                params["post_shortcode"] = filters.post_shortcode
            if filters.landing_page_slug:
                clauses.append(f"{alias_landing} = %(landing_page_slug)s")
                params["landing_page_slug"] = filters.landing_page_slug
            return clauses, params

        try:
            with self.repository.read() as tx:
                event_clauses = [
                    "(e.ocorrido_em AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(horizon)s"
                ]
                event_params = dict(base_params)
                slugs, slug_params = slug_filters("c.slug", "p.shortcode", "lp.slug")
                event_clauses.extend(slugs)
                event_params.update(slug_params)
                if filters.utm_content:
                    event_clauses.append("e.utm_content = %(utm_content)s")
                    event_params["utm_content"] = filters.utm_content
                if filters.segmento:
                    event_clauses.append("COALESCE(e.segmento, l.segmento) = %(segmento)s")
                    event_params["segmento"] = filters.segmento
                if filters.service_type_slug:
                    event_clauses.append("COALESCE(e.tipo_servico, st.slug) = %(service_type_slug)s")
                    event_params["service_type_slug"] = filters.service_type_slug
                if filters.origem:
                    if filters.origem not in {"insights", "manual"}:
                        event_clauses.append("e.origem = %(origem)s")
                        event_params["origem"] = filters.origem
                if filters.responsavel_id:
                    event_clauses.append("l.responsavel_id = %(responsavel_id)s")
                    event_params["responsavel_id"] = filters.responsavel_id
                if filters.etapa:
                    event_clauses.append("e.tipo = %(etapa_tipo)s")
                    event_params["etapa_tipo"] = filters.etapa
                events = [dict(row) for row in tx.conn.execute(
                    f"""
                    SELECT e.id, e.tipo, e.ocorrido_em, e.recebido_em, e.origem, e.lead_id,
                           e.visit_id, e.campaign_id, e.post_id, e.landing_page_id, e.utm_content,
                           e.ator_id, e.propriedades,
                           COALESCE(e.segmento, l.segmento) AS segmento,
                           COALESCE(e.tipo_servico, st.slug) AS tipo_servico,
                           c.slug AS campaign_slug, p.shortcode AS post_shortcode,
                           lp.slug AS landing_page_slug
                    FROM event e
                    LEFT JOIN lead l ON l.id = e.lead_id
                    LEFT JOIN service_type st ON st.id = l.service_type_id
                    LEFT JOIN campaign c ON c.id = e.campaign_id
                    LEFT JOIN instagram_post p ON p.id = e.post_id
                    LEFT JOIN landing_page lp ON lp.id = e.landing_page_id
                    WHERE {' AND '.join(event_clauses)}
                    """,
                    event_params,
                ).fetchall()]

                lead_clauses = ["(l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s"]
                lead_params = dict(base_params)
                slugs, slug_params = slug_filters("c.slug", "p.shortcode", "lp.slug")
                lead_clauses.extend(slugs)
                lead_params.update(slug_params)
                if filters.utm_content:
                    lead_clauses.append(
                        "EXISTS (SELECT 1 FROM event e3 WHERE e3.lead_id = l.id "
                        "AND e3.utm_content = %(utm_content)s)"
                    )
                    lead_params["utm_content"] = filters.utm_content
                if filters.segmento:
                    lead_clauses.append("l.segmento = %(segmento)s")
                    lead_params["segmento"] = filters.segmento
                if filters.service_type_slug:
                    lead_clauses.append("st.slug = %(service_type_slug)s")
                    lead_params["service_type_slug"] = filters.service_type_slug
                if filters.responsavel_id:
                    lead_clauses.append("l.responsavel_id = %(responsavel_id)s")
                    lead_params["responsavel_id"] = filters.responsavel_id
                if filters.origem and filters.origem not in {"insights", "manual"}:
                    lead_params["origem"] = filters.origem
                pii_columns = ", l.nome, l.email, l.phone_e164" if include_pii else ""
                pii_join = ""
                if filters.origem and filters.origem not in {"insights", "manual"}:
                    pii_join = (
                        " AND EXISTS (SELECT 1 FROM event e2 WHERE e2.lead_id = l.id "
                        "AND e2.origem = %(origem)s)"
                    )
                leads = [dict(row) for row in tx.conn.execute(
                    f"""
                    SELECT l.id, l.segmento, l.porte_equipe, l.status, l.score, l.faixa_score,
                           l.created_at, l.primeira_resposta_em, l.responsavel_id,
                           l.campaign_id, l.post_id, l.landing_page_id, l.visit_id,
                           st.slug AS service_type_slug, c.slug AS campaign_slug,
                           p.shortcode AS post_shortcode, lp.slug AS landing_page_slug,
                           u.nome AS responsavel_nome{pii_columns}
                    FROM lead l
                    LEFT JOIN service_type st ON st.id = l.service_type_id
                    LEFT JOIN campaign c ON c.id = l.campaign_id
                    LEFT JOIN instagram_post p ON p.id = l.post_id
                    LEFT JOIN landing_page lp ON lp.id = l.landing_page_id
                    LEFT JOIN app_user u ON u.id = l.responsavel_id
                    WHERE {' AND '.join(lead_clauses)}{pii_join}
                    """,
                    lead_params,
                ).fetchall()]

                metric_clauses = ["m.coletado_em <= %(collected_end)s"]
                metric_params = dict(base_params)
                if filters.campaign_slug:
                    metric_clauses.append("c.slug = %(campaign_slug)s")
                    metric_params["campaign_slug"] = filters.campaign_slug
                if filters.post_shortcode:
                    metric_clauses.append("p.shortcode = %(post_shortcode)s")
                    metric_params["post_shortcode"] = filters.post_shortcode
                if filters.origem:
                    metric_clauses.append("m.origem = %(origem)s")
                    metric_params["origem"] = filters.origem
                instagram_metrics = [dict(row) for row in tx.conn.execute(
                    f"""
                    SELECT m.id, m.post_id, m.origem, m.coletado_em, m.alcance,
                           m.impressoes, m.cliques_link
                    FROM instagram_post_metric m
                    JOIN instagram_post p ON p.id = m.post_id
                    LEFT JOIN campaign c ON c.id = p.campaign_id
                    WHERE {' AND '.join(metric_clauses)}
                    """,
                    metric_params,
                ).fetchall()]

                opportunity_rows = [dict(row) for row in tx.conn.execute(
                    """
                    SELECT o.id, o.lead_id, o.etapa, o.created_at
                    FROM opportunity o
                    JOIN lead l ON l.id = o.lead_id
                    WHERE (l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s
                    """,
                    base_params,
                ).fetchall()]
                stage_rows = [dict(row) for row in tx.conn.execute(
                    """
                    SELECT h.id, h.opportunity_id, h.de_etapa, h.para_etapa, h.alterado_em
                    FROM opportunity_stage_history h
                    JOIN opportunity o ON o.id = h.opportunity_id
                    JOIN lead l ON l.id = o.lead_id
                    WHERE (l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s
                    """,
                    base_params,
                ).fetchall()]
                config_rows = [dict(row) for row in tx.conn.execute(
                    """
                    SELECT mc.id, mc.professional_id AS lead_id, st.slug AS service_type_slug,
                           mc.intervalo_dias, mc.antecedencia_dias, mc.ativa
                    FROM maintenance_config mc
                    JOIN service_type st ON st.id = mc.service_type_id
                    JOIN lead l ON l.id = mc.professional_id
                    WHERE (l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s
                    """,
                    base_params,
                ).fetchall()]
                rule_rows = [dict(row) for row in tx.conn.execute(
                    """
                    SELECT r.id, r.lead_id, st.slug AS service_type_slug, r.created_at, r.ativa
                    FROM maintenance_rule r
                    JOIN service_type st ON st.id = r.service_type_id
                    JOIN lead l ON l.id = r.lead_id
                    WHERE (l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s
                    """,
                    base_params,
                ).fetchall()]
                reminder_rows = [dict(row) for row in tx.conn.execute(
                    """
                    SELECT r.id, r.maintenance_rule_id, r.data_alvo, r.status,
                           r.agendado_em, r.enviado_em, r.confirmado_em, r.reagendado_em
                    FROM reminder r
                    JOIN maintenance_rule mr ON mr.id = r.maintenance_rule_id
                    JOIN lead l ON l.id = mr.lead_id
                    WHERE (l.created_at AT TIME ZONE %(tz)s)::date BETWEEN %(start)s AND %(end)s
                    """,
                    base_params,
                ).fetchall()]
                user_rows = [dict(row) for row in tx.conn.execute(
                    "SELECT id, external_subject, nome, role, ativa FROM app_user"
                ).fetchall()]
                campaigns = [dict(row) for row in tx.conn.execute("SELECT id, slug, nome FROM campaign").fetchall()]
                posts = [dict(row) for row in tx.conn.execute(
                    "SELECT id, campaign_id, shortcode, publicado_em, variante FROM instagram_post"
                ).fetchall()]
                landings = [dict(row) for row in tx.conn.execute(
                    "SELECT id, slug, variante FROM landing_page"
                ).fetchall()]
                services = [dict(row) for row in tx.conn.execute(
                    "SELECT id, slug, rotulo FROM service_type"
                ).fetchall()]
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao consultar o dashboard.") from exc

        return DashboardDataset(
            events=events,
            leads=leads,
            campaigns=campaigns,
            posts=posts,
            landing_pages=landings,
            service_types=services,
            instagram_metrics=instagram_metrics,
            opportunities=opportunity_rows,
            stage_history=stage_rows,
            maintenance_configs=config_rows,
            maintenance_rules=rule_rows,
            reminders=reminder_rows,
            app_users=user_rows,
        )

    def upsert_metric(self, payload: InstagramMetricIn, principal: Principal) -> tuple[UUID, bool]:
        collected = payload.coletado_em
        if collected > datetime.now(timezone.utc):
            raise validation_error({"coletado_em": "Não é possível importar data futura."})
        try:
            with self.repository.transaction() as tx:
                post = tx.conn.execute(
                    "SELECT id FROM instagram_post WHERE shortcode = %s", (payload.post_shortcode,)
                ).fetchone()
                if not post:
                    raise validation_error({"post_shortcode": "Post não encontrado."})
                row = tx.conn.execute(
                    """
                    INSERT INTO instagram_post_metric
                      (post_id, origem, coletado_em, alcance, impressoes, cliques_link,
                       importado_por, notas)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (post_id, origem, coletado_em) DO UPDATE
                      SET alcance = EXCLUDED.alcance,
                          impressoes = EXCLUDED.impressoes,
                          cliques_link = EXCLUDED.cliques_link,
                          importado_por = EXCLUDED.importado_por,
                          notas = EXCLUDED.notas
                    RETURNING id, (xmax = 0) AS inserido
                    """,
                    (
                        post["id"], payload.origem, collected, payload.alcance,
                        payload.impressoes, payload.cliques_link, principal.user_id, payload.notas,
                    ),
                ).fetchone()
                return row["id"], bool(row["inserido"])
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao importar métrica.") from exc

    def insert_event(self, payload: DashboardEventIn, key: str, principal: Principal) -> tuple[UUID, bool]:
        fingerprint = fingerprint_payload({
            "tipo": payload.tipo,
            "occurred_at": payload.ocorrido_em.isoformat(),
            "lead_id": str(payload.lead_id) if payload.lead_id else None,
            "visit_id": str(payload.visit_id) if payload.visit_id else None,
            "propriedades": payload.propriedades,
        })
        try:
            with self.repository.transaction() as tx:
                existing = tx.get_event_by_key(key)
                if existing:
                    if existing["fingerprint"] != fingerprint:
                        raise ApiError(409, "IDEMPOTENCY_KEY_REUSE", "Chave já usada com outro evento.")
                    return existing["id"], False
                campaign_id = None
                post_id = None
                landing_id = None
                segmento = payload.segmento
                tipo_servico = payload.service_type_slug
                if payload.lead_id:
                    lead = tx.conn.execute(
                        """
                        SELECT l.id, l.segmento, l.campaign_id, l.post_id, l.landing_page_id,
                               st.slug AS service_type_slug
                        FROM lead l
                        JOIN service_type st ON st.id = l.service_type_id
                        WHERE l.id = %s
                        """,
                        (payload.lead_id,),
                    ).fetchone()
                    if not lead:
                        raise validation_error({"lead_id": "Lead não encontrado."})
                    campaign_id = lead["campaign_id"]
                    post_id = lead["post_id"]
                    landing_id = lead["landing_page_id"]
                    segmento = segmento or lead["segmento"]
                    tipo_servico = tipo_servico or lead["service_type_slug"]
                if payload.campaign_slug:
                    campaign = tx.conn.execute(
                        "SELECT id FROM campaign WHERE slug = %s", (payload.campaign_slug,)
                    ).fetchone()
                    if not campaign:
                        raise validation_error({"campaign_slug": "Campanha não encontrada."})
                    campaign_id = campaign["id"]
                if payload.post_shortcode:
                    post = tx.conn.execute(
                        "SELECT id FROM instagram_post WHERE shortcode = %s", (payload.post_shortcode,)
                    ).fetchone()
                    if not post:
                        raise validation_error({"post_shortcode": "Post não encontrado."})
                    post_id = post["id"]
                if payload.landing_page_slug:
                    landing = tx.conn.execute(
                        "SELECT id FROM landing_page WHERE slug = %s", (payload.landing_page_slug,)
                    ).fetchone()
                    if not landing:
                        raise validation_error({"landing_page_slug": "Landing não encontrada."})
                    landing_id = landing["id"]
                event_id = tx.insert_event(EventRecord(
                    tipo=payload.tipo,
                    ocorrido_em=payload.ocorrido_em,
                    origem="api",
                    ator_tipo="app_user",
                    ator_id=principal.user_id,
                    lead_id=payload.lead_id,
                    visit_id=payload.visit_id,
                    campaign_id=campaign_id,
                    post_id=post_id,
                    landing_page_id=landing_id,
                    utm_content=payload.utm_content,
                    segmento=segmento,
                    tipo_servico=tipo_servico,
                    propriedades=payload.propriedades,
                    chave_idempotencia=key,
                    fingerprint=fingerprint,
                ))
                return event_id, True
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao registrar evento.") from exc
