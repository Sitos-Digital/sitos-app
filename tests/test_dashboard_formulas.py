from __future__ import annotations

import pytest

from app.dashboard import build_report, rate_metric
from app.errors import ApiError
from tests.dashboard_data import principal, sample_dataset, sample_filters


def metrics(report: dict, code: str) -> list[dict]:
    return [
        metric
        for row in report["rows"]
        for metric in row.get("metricas", [])
        if metric["codigo"] == code
    ]


def test_overview_counts_and_conversion_cohorts():
    report = build_report("visao-geral", sample_dataset(), sample_filters(), principal())

    assert metrics(report, "visitas")[0]["valor"] == "3"
    assert metrics(report, "leads")[0]["valor"] == "3"
    landing = metrics(report, "landing_para_lead")[0]
    assert landing["numerador"] == 3
    assert landing["denominador"] == 3
    assert landing["valor"] == "100.0%"
    lead_qualified = metrics(report, "lead_created_para_lead_qualified")[0]
    assert lead_qualified["numerador"] == 2
    assert lead_qualified["denominador"] == 3
    assert lead_qualified["valor"] == "66.7%"
    assert "14d" in lead_qualified["janela"]
    proposal_close = metrics(report, "proposal_sent_para_deal_won")[0]
    assert proposal_close["numerador"] == 1
    assert proposal_close["denominador"] == 1
    assert proposal_close["status"] == "inconclusivo"
    assert metrics(report, "p50_resposta")[0]["valor"] == "27.0 h"
    coverage = metrics(report, "cobertura_atribuicao")[0]
    assert coverage["numerador"] == coverage["denominador"] == 13


def test_rate_states_are_explicit():
    empty = rate_metric("a", "A", 0, 0, "acao", window="janela", min_denominator=30)
    assert empty["valor"] == "—"
    assert empty["status"] == "sem_denominador"
    assert empty["numerador"] == 0 and empty["denominador"] == 0

    small = rate_metric("b", "B", 1, 10, "acao", window="janela", min_denominator=30)
    assert small["status"] == "inconclusivo"
    assert small["percentual"] is None

    valid = rate_metric("c", "C", 3, 4, "acao", window="janela", min_denominator=2)
    assert valid["valor"] == "75.0%"
    assert valid["percentual"] == 75.0


def test_publications_show_manual_snapshot_provenance_and_reference_label():
    report = build_report("publicacoes-campanhas", sample_dataset(), sample_filters(), principal())

    assert len(report["rows"]) == 1
    reach = metrics(report, "alcance")[0]
    assert reach["valor"] == "1000"
    assert reach["origem"] == "insights"
    assert reach["coletado_em"].startswith("2026-12-07")
    assert "não são somados" in reach["observacao"]
    clicks = metrics(report, "clique_lead")[0]
    assert clicks["numerador"] == 3
    assert clicks["denominador"] == 120
    assert "não causal" in clicks["observacao"]


def test_landing_view_form_abandonment():
    report = build_report("landing-pages", sample_dataset(), sample_filters(), principal())

    assert metrics(report, "visitas_landing")[0]["valor"] == "3"
    assert metrics(report, "form_start")[0]["valor"] == "2"
    abandonment = metrics(report, "abandono")[0]
    assert abandonment["numerador"] == 0
    assert abandonment["denominador"] == 2
    assert abandonment["valor"] == "0.0%"
    assert metrics(report, "conversao_landing")[0]["valor"] == "100.0%"


def test_leads_view_keeps_individual_rows_only_for_authorized_roles():
    admin_report = build_report("leads-vendas", sample_dataset(), sample_filters(), principal())
    individual = [row for row in admin_report["rows"] if row.get("tipo_linha") == "individual"]
    assert len(individual) == 3
    assert all("contato" in row["dimensoes"] for row in individual)
    assert metrics(admin_report, "qualidade_score")

    aggregate_report = build_report(
        "leads-vendas", sample_dataset(), sample_filters(), principal("comercial")
    )
    assert [row for row in aggregate_report["rows"] if row.get("tipo_linha") == "individual"]

    with pytest.raises(ApiError) as exc:
        build_report("leads-vendas", sample_dataset(), sample_filters(), principal("conteudo"))
    assert exc.value.status_code == 403


def test_reminders_view_reports_no_telemetry_without_fake_zeros():
    report = build_report("lembretes-manutencao", sample_dataset(), sample_filters(), principal("produto"))

    telemetry = metrics(report, "telemetria")[0]
    assert telemetry["valor"] == "sem telemetria"
    assert telemetry["status"] == "sem_telemetria"
    rules = metrics(report, "regras_configuradas")[0]
    assert rules["valor"] == "1"
    row = report["rows"][0]
    assert row["dimensoes"]["X_dias"] == "30"
    assert row["dimensoes"]["R_dias"] == "5"


def test_product_telemetry_enables_reminder_rates():
    dataset = sample_dataset()
    dataset.events.extend([
        {
            "id": "ev-rule", "tipo": "maintenance_rule_created", "ocorrido_em": "2026-12-08T12:00:00+00:00",
            "recebido_em": "2026-12-08T13:00:00+00:00", "origem": "api", "lead_id": None,
            "visit_id": None, "campaign_id": None, "post_id": None, "landing_page_id": None,
            "utm_content": None, "segmento": None, "tipo_servico": "eletricista", "propriedades": {},
        },
        {
            "id": "ev-scheduled", "tipo": "reminder_scheduled", "ocorrido_em": "2026-12-09T12:00:00+00:00",
            "recebido_em": "2026-12-09T13:00:00+00:00", "origem": "api", "lead_id": None,
            "visit_id": None, "campaign_id": None, "post_id": None, "landing_page_id": None,
            "utm_content": None, "segmento": None, "tipo_servico": "eletricista",
            "propriedades": {"proxima_data": "2027-01-05", "data_alvo": "2026-12-31"},
        },
        {
            "id": "ev-sent", "tipo": "reminder_sent", "ocorrido_em": "2026-12-10T12:00:00+00:00",
            "recebido_em": "2026-12-10T13:00:00+00:00", "origem": "api", "lead_id": None,
            "visit_id": None, "campaign_id": None, "post_id": None, "landing_page_id": None,
            "utm_content": None, "segmento": None, "tipo_servico": "eletricista", "propriedades": {},
        },
    ])
    report = build_report("lembretes-manutencao", dataset, sample_filters(), principal("produto"))

    assert metrics(report, "telemetria") == []
    assert metrics(report, "lembretes_agendados")[0]["valor"] == "0"
    assert metrics(report, "taxa_envio")[0]["status"] == "sem_denominador"
    assert metrics(report, "antecedencia_media")[0]["valor"] == "5.0 dias"
