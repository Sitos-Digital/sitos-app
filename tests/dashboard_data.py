from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from app.auth import Principal
from app.dashboard import DashboardDataset, DashboardFilters


CAMPAIGN_ID = UUID("10000000-0000-0000-0000-000000000001")
POST_ID = UUID("20000000-0000-0000-0000-000000000001")
LANDING_ID = UUID("30000000-0000-0000-0000-000000000001")
SERVICE_ID = UUID("40000000-0000-0000-0000-000000000001")
OWNER_ID = UUID("50000000-0000-0000-0000-000000000001")
LEAD_IDS = [
    UUID("60000000-0000-0000-0000-000000000001"),
    UUID("60000000-0000-0000-0000-000000000002"),
    UUID("60000000-0000-0000-0000-000000000003"),
]
VISIT_IDS = [
    UUID("70000000-0000-0000-0000-000000000001"),
    UUID("70000000-0000-0000-0000-000000000002"),
    UUID("70000000-0000-0000-0000-000000000003"),
]


def moment(day: int, hour: int = 12) -> str:
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc).isoformat()


def event(event_id: str, kind: str, day: int, **changes) -> dict:
    row = {
        "id": event_id,
        "tipo": kind,
        "ocorrido_em": moment(day),
        "recebido_em": moment(day, 13),
        "origem": "api" if kind != "landing_view" else "landing",
        "lead_id": None,
        "visit_id": None,
        "campaign_id": CAMPAIGN_ID,
        "post_id": POST_ID,
        "landing_page_id": LANDING_ID,
        "utm_content": "autonomo-a",
        "segmento": "autonomo",
        "tipo_servico": "eletricista",
        "propriedades": {},
    }
    row.update(changes)
    return row


def sample_dataset() -> DashboardDataset:
    return DashboardDataset(
        events=[
            event("ev-view-1", "landing_view", 1, visit_id=VISIT_IDS[0], origem="landing"),
            event("ev-view-2", "landing_view", 1, visit_id=VISIT_IDS[1], origem="landing"),
            event("ev-view-3", "landing_view", 1, visit_id=VISIT_IDS[2], origem="landing"),
            event("ev-form-1", "form_start", 1, visit_id=VISIT_IDS[0], origem="landing"),
            event("ev-form-2", "form_start", 1, visit_id=VISIT_IDS[1], origem="landing"),
            event("ev-lead-1", "lead_created", 2, lead_id=LEAD_IDS[0], visit_id=VISIT_IDS[0]),
            event("ev-lead-2", "lead_created", 2, lead_id=LEAD_IDS[1], visit_id=VISIT_IDS[1]),
            event("ev-lead-3", "lead_created", 2, lead_id=LEAD_IDS[2], visit_id=VISIT_IDS[2]),
            event("ev-qual-1", "lead_qualified", 3, lead_id=LEAD_IDS[0]),
            event("ev-demo-1", "demo_booked", 4, lead_id=LEAD_IDS[0]),
            event("ev-proposal-1", "proposal_sent", 5, lead_id=LEAD_IDS[0]),
            event("ev-win-1", "deal_won", 6, lead_id=LEAD_IDS[0]),
            event("ev-qual-2", "lead_qualified", 4, lead_id=LEAD_IDS[1]),
            event("ev-qual-3", "lead_qualified", 25, lead_id=LEAD_IDS[2]),
        ],
        leads=[
            {
                "id": LEAD_IDS[0], "segmento": "autonomo", "porte_equipe": 1,
                "status": "ganho", "score": 75, "faixa_score": "70-100",
                "created_at": moment(2), "primeira_resposta_em": moment(3, 15),
                "responsavel_id": OWNER_ID, "responsavel_nome": "Responsável comercial",
                "campaign_id": CAMPAIGN_ID, "post_id": POST_ID,
                "landing_page_id": LANDING_ID, "service_type_slug": "eletricista",
                "nome": "Lead Um", "email": "um@example.invalid", "phone_e164": None,
                "utm_content": "autonomo-a",
            },
            {
                "id": LEAD_IDS[1], "segmento": "autonomo", "porte_equipe": 2,
                "status": "qualificado", "score": 50, "faixa_score": "40-69",
                "created_at": moment(2), "primeira_resposta_em": None,
                "responsavel_id": OWNER_ID, "responsavel_nome": "Responsável comercial",
                "campaign_id": CAMPAIGN_ID, "post_id": POST_ID,
                "landing_page_id": LANDING_ID, "service_type_slug": "eletricista",
                "nome": "Lead Dois", "email": "dois@example.invalid", "phone_e164": None,
                "utm_content": "autonomo-a",
            },
            {
                "id": LEAD_IDS[2], "segmento": "autonomo", "porte_equipe": 1,
                "status": "novo", "score": 30, "faixa_score": "0-39",
                "created_at": moment(2), "primeira_resposta_em": None,
                "responsavel_id": OWNER_ID, "responsavel_nome": "Responsável comercial",
                "campaign_id": CAMPAIGN_ID, "post_id": POST_ID,
                "landing_page_id": LANDING_ID, "service_type_slug": "eletricista",
                "nome": "Lead Três", "email": "tres@example.invalid", "phone_e164": None,
                "utm_content": "autonomo-a",
            },
        ],
        campaigns=[{"id": CAMPAIGN_ID, "slug": "campanha-outubro", "nome": "Campanha outubro"}],
        posts=[{
            "id": POST_ID, "campaign_id": CAMPAIGN_ID, "shortcode": "POST123",
            "publicado_em": moment(1), "variante": "autonomo-a",
        }],
        landing_pages=[{"id": LANDING_ID, "slug": "autonomo", "variante": "autonomo"}],
        service_types=[{"id": SERVICE_ID, "slug": "eletricista", "rotulo": "Elétrica"}],
        instagram_metrics=[{
            "id": UUID("80000000-0000-0000-0000-000000000001"),
            "post_id": POST_ID, "origem": "insights", "coletado_em": moment(7),
            "alcance": 1000, "impressoes": 3000, "cliques_link": 120,
        }],
        opportunities=[{
            "id": UUID("90000000-0000-0000-0000-000000000001"),
            "lead_id": LEAD_IDS[0], "etapa": "ganho", "created_at": moment(2),
        }],
        stage_history=[
            {
                "id": UUID("a0000000-0000-0000-0000-000000000001"),
                "opportunity_id": UUID("90000000-0000-0000-0000-000000000001"),
                "para_etapa": "qualificado", "alterado_em": moment(3),
            },
            {
                "id": UUID("a0000000-0000-0000-0000-000000000002"),
                "opportunity_id": UUID("90000000-0000-0000-0000-000000000001"),
                "para_etapa": "ganho", "alterado_em": moment(6),
            },
        ],
        maintenance_configs=[{
            "id": UUID("b0000000-0000-0000-0000-000000000001"),
            "lead_id": LEAD_IDS[0], "service_type_slug": "eletricista",
            "intervalo_dias": 30, "antecedencia_dias": 5, "ativa": True,
        }],
        maintenance_rules=[{
            "id": UUID("c0000000-0000-0000-0000-000000000001"),
            "lead_id": LEAD_IDS[0], "service_type_slug": "eletricista",
            "created_at": moment(7), "ativa": True,
        }],
        app_users=[{
            "id": OWNER_ID, "external_subject": "demo-comercial",
            "nome": "Responsável comercial", "role": "comercial", "ativa": True,
        }],
    )


def sample_filters() -> DashboardFilters:
    from app.dashboard import parse_filters

    return parse_filters(
        datetime(2026, 12, 1).date(),
        datetime(2026, 12, 14).date(),
        conversion_window_days=14,
        min_denominator=2,
    )


def principal(role: str = "admin", user_id: UUID | None = None) -> Principal:
    return Principal(subject=f"demo-{role}", role=role, user_id=user_id or OWNER_ID)
