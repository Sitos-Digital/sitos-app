from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.settings import Settings


def _moment(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


def _fixed(value: str) -> UUID:
    return UUID(value)


def seed(dsn: str) -> dict[str, int]:
    counts = {"users": 0, "leads": 0, "events": 0, "metrics": 0, "maintenance": 0}
    users = [
        ("demo-admin", "Administrador de exemplo", "admin"),
        ("demo-conteudo", "Conteúdo de exemplo", "conteudo"),
        ("demo-landing", "CRO de exemplo", "landing"),
        ("demo-comercial", "Comercial de exemplo", "comercial"),
        ("demo-produto", "Produto de exemplo", "produto"),
        ("demo-privacidade", "Privacidade de exemplo", "privacidade"),
    ]
    lead_ids = [
        _fixed("60000000-0000-0000-0000-000000000001"),
        _fixed("60000000-0000-0000-0000-000000000002"),
        _fixed("60000000-0000-0000-0000-000000000003"),
    ]
    visit_ids = [
        _fixed("70000000-0000-0000-0000-000000000001"),
        _fixed("70000000-0000-0000-0000-000000000002"),
        _fixed("70000000-0000-0000-0000-000000000003"),
    ]
    owner_id = _fixed("50000000-0000-0000-0000-000000000001")
    campaign_id = _fixed("10000000-0000-0000-0000-000000000001")
    post_id = _fixed("20000000-0000-0000-0000-000000000001")
    landing_id = _fixed("30000000-0000-0000-0000-000000000001")
    config_id = _fixed("b0000000-0000-0000-0000-000000000001")
    rule_id = _fixed("c0000000-0000-0000-0000-000000000001")

    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            for subject, name, role in users:
                conn.execute(
                    """
                    INSERT INTO app_user (id, external_subject, nome, role, ativa)
                    VALUES (gen_random_uuid(), %s, %s, %s, true)
                    ON CONFLICT (external_subject) DO UPDATE SET nome = EXCLUDED.nome, role = EXCLUDED.role
                    """,
                    (subject, name, role),
                )
                counts["users"] += 1

            conn.execute(
                """
                INSERT INTO campaign (id, slug, nome, status)
                VALUES (%s, 'dashboard-outubro', 'Campanha de exemplo', 'ativa')
                ON CONFLICT (slug) DO UPDATE SET nome = EXCLUDED.nome, status = 'ativa'
                """,
                (campaign_id,),
            )
            conn.execute(
                """
                INSERT INTO instagram_post (id, campaign_id, shortcode, legenda, publicado_em, variante)
                VALUES (%s, %s, 'DASH001', 'Post de exemplo sem pixel', %s, 'autonomo-a')
                ON CONFLICT (shortcode) DO UPDATE SET campaign_id = EXCLUDED.campaign_id
                """,
                (post_id, campaign_id, _moment(1)),
            )
            conn.execute(
                """
                INSERT INTO landing_page (id, slug, variante, headline, cta, status)
                VALUES (%s, 'autonomo', 'autonomo', 'Organize suas ordens', 'Ver demonstracao', 'ativa')
                ON CONFLICT (slug) DO UPDATE SET status = 'ativa'
                """,
                (landing_id,),
            )

            service = conn.execute(
                "SELECT id FROM service_type WHERE slug = 'eletricista'"
            ).fetchone()
            owner = conn.execute(
                "SELECT id FROM app_user WHERE external_subject = 'demo-comercial'"
            ).fetchone()
            admin = conn.execute(
                "SELECT id FROM app_user WHERE external_subject = 'demo-admin'"
            ).fetchone()
            landing = conn.execute(
                "SELECT id FROM landing_page WHERE slug = 'autonomo'"
            ).fetchone()
            campaign = conn.execute(
                "SELECT id FROM campaign WHERE slug = 'dashboard-outubro'"
            ).fetchone()
            post = conn.execute(
                "SELECT id FROM instagram_post WHERE shortcode = 'DASH001'"
            ).fetchone()
            if not service or not owner or not admin or not landing or not campaign or not post:
                raise SystemExit("Execute app.migrate e app.bootstrap antes de semear o exemplo.")
            owner_id = owner[0]
            admin_id = admin[0]
            landing_id = landing[0]
            campaign_id = campaign[0]
            post_id = post[0]

            for index, (lead_id, name, email, status, score, band, response_day) in enumerate([
                (lead_ids[0], "Lead Um", "lead1@example.invalid", "ganho", 75, "70-100", 3),
                (lead_ids[1], "Lead Dois", "lead2@example.invalid", "qualificado", 50, "40-69", None),
                (lead_ids[2], "Lead Tres", "lead3@example.invalid", "novo", 30, "0-39", None),
            ]):
                conn.execute(
                    """
                    INSERT INTO lead (
                      id, nome, email, email_key, empresa, segmento, service_type_id,
                      porte_equipe, status, score, faixa_score, campaign_id, post_id,
                      landing_page_id, responsavel_id, visit_id, dedup_scope_key,
                      primeira_resposta_em, created_at
                    ) VALUES (
                      %s, %s, %s, lower(%s), 'Empresa de exemplo', 'autonomo', %s,
                      %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                      status = EXCLUDED.status, score = EXCLUDED.score,
                      faixa_score = EXCLUDED.faixa_score,
                      responsavel_id = EXCLUDED.responsavel_id,
                      primeira_resposta_em = EXCLUDED.primeira_resposta_em
                    """,
                    (
                        lead_id, name, email, email, service[0], index + 1, status,
                        score, band, campaign_id, post_id, landing_id,
                        admin_id if index == 2 else owner_id,
                        visit_ids[index], f"dashboard-sample-{index + 1}",
                        _moment(response_day, 15) if response_day else None, _moment(2),
                    ),
                )
                counts["leads"] += 1

            event_rows = [
                ("sample-view-1", "landing_view", 1, None, visit_ids[0], "landing"),
                ("sample-view-2", "landing_view", 1, None, visit_ids[1], "landing"),
                ("sample-view-3", "landing_view", 1, None, visit_ids[2], "landing"),
                ("sample-form-1", "form_start", 1, None, visit_ids[0], "landing"),
                ("sample-form-2", "form_start", 1, None, visit_ids[1], "landing"),
                ("sample-lead-1", "lead_created", 2, lead_ids[0], visit_ids[0], "api"),
                ("sample-lead-2", "lead_created", 2, lead_ids[1], visit_ids[1], "api"),
                ("sample-lead-3", "lead_created", 2, lead_ids[2], visit_ids[2], "api"),
                ("sample-qual-1", "lead_qualified", 3, lead_ids[0], None, "api"),
                ("sample-demo-1", "demo_booked", 4, lead_ids[0], None, "api"),
                ("sample-proposal-1", "proposal_sent", 5, lead_ids[0], None, "api"),
                ("sample-win-1", "deal_won", 6, lead_ids[0], None, "api"),
                ("sample-qual-2", "lead_qualified", 4, lead_ids[1], None, "api"),
                ("sample-qual-3", "lead_qualified", 25, lead_ids[2], None, "api"),
            ]
            for key, kind, day, lead_id, visit_id, origin in event_rows:
                conn.execute(
                    """
                    INSERT INTO event (
                      id, tipo, ocorrido_em, recebido_em, origem, lead_id, visit_id,
                      campaign_id, post_id, landing_page_id, utm_content, segmento,
                      tipo_servico, propriedades, chave_idempotencia, fingerprint
                    ) VALUES (
                      gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, %s, %s,
                      'autonomo-a', 'autonomo', 'eletricista', %s::jsonb, %s, %s
                    )
                    ON CONFLICT (chave_idempotencia) WHERE chave_idempotencia IS NOT NULL DO NOTHING
                    """,
                    (
                        kind, _moment(day), _moment(day, 13), origin, lead_id, visit_id,
                        campaign_id, post_id, landing_id, Jsonb({}), key,
                        f"sample-fingerprint-{key}",
                    ),
                )
                counts["events"] += 1

            conn.execute(
                """
                INSERT INTO instagram_post_metric
                  (post_id, origem, coletado_em, alcance, impressoes, cliques_link, notas)
                VALUES (%s, 'insights', %s, 1000, 3000, 120, 'Snapshot transcrito do Insights')
                ON CONFLICT (post_id, origem, coletado_em) DO UPDATE SET
                  alcance = EXCLUDED.alcance, impressoes = EXCLUDED.impressoes,
                  cliques_link = EXCLUDED.cliques_link, notas = EXCLUDED.notas
                """,
                (post_id, _moment(7)),
            )
            counts["metrics"] += 1

            conn.execute(
                """
                INSERT INTO maintenance_config
                  (id, professional_id, service_type_id, aplica_manutencao_periodica,
                   intervalo_dias, antecedencia_dias, ativa)
                VALUES (%s, %s, %s, true, 30, 5, true)
                ON CONFLICT (professional_id, service_type_id) DO UPDATE SET
                  intervalo_dias = 30, antecedencia_dias = 5, ativa = true
                """,
                (config_id, lead_ids[0], service[0]),
            )
            conn.execute(
                """
                INSERT INTO maintenance_rule
                  (id, maintenance_config_id, lead_id, service_type_id,
                   intervalo_dias_snapshot, ultima_execucao, proxima_data,
                   antecedencia_snapshot, ativa)
                VALUES (%s, %s, %s, %s, 30, DATE '2026-12-05', DATE '2027-01-04', 5, true)
                ON CONFLICT (id) DO UPDATE SET ativa = true
                """,
                (rule_id, config_id, lead_ids[0], service[0]),
            )
            conn.execute(
                """
                INSERT INTO reminder
                  (maintenance_rule_id, data_alvo, proxima_data_snapshot,
                   antecedencia_snapshot, status, agendado_em)
                VALUES (%s, DATE '2026-12-30', DATE '2027-01-04', 5, 'agendado', %s)
                ON CONFLICT (maintenance_rule_id, data_alvo) DO NOTHING
                """,
                (rule_id, _moment(8)),
            )
            counts["maintenance"] += 1
    return counts


def main() -> None:
    settings = Settings.from_env()
    if not settings.database_url:
        raise SystemExit("DATABASE_URL nao configurado.")
    print(seed(settings.database_url))


if __name__ == "__main__":
    main()
