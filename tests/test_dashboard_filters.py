from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.dashboard import filter_dataset
from app.dashboard_repository import DashboardRepository
from app.errors import ApiError
from tests.dashboard_data import OWNER_ID, principal, sample_dataset, sample_filters


def test_filters_reject_invalid_ranges_and_identifiers():
    from app.dashboard import parse_filters

    with pytest.raises(ApiError) as exc:
        parse_filters(date(2026, 12, 14), date(2026, 12, 1))
    assert exc.value.status_code == 422

    with pytest.raises(ApiError):
        parse_filters(date(2026, 12, 1), date(2026, 12, 14), responsavel_id="not-a-uuid")

    with pytest.raises(ApiError):
        parse_filters(date(2026, 12, 1), date(2026, 12, 14), origem="pixel")

    with pytest.raises(ApiError):
        parse_filters(date(2026, 12, 1), date(2026, 12, 14), etapa="inexistente")


def test_post_filter_limits_events_leads_and_snapshots():
    dataset = sample_dataset()
    filters = replace(sample_filters(), post_shortcode="POST123")
    result = filter_dataset(dataset, filters)
    assert len(result.events) == 14
    assert len(result.leads) == 3
    assert len(result.instagram_metrics) == 1

    filters = replace(sample_filters(), post_shortcode="POST999")
    result = filter_dataset(dataset, filters)
    assert result.events == []
    assert result.leads == []
    assert result.instagram_metrics == []


def test_insights_origin_keeps_funnel_events_and_filters_only_snapshots():
    result = filter_dataset(sample_dataset(), replace(sample_filters(), origem="insights"))
    assert len(result.events) == 14
    assert len(result.instagram_metrics) == 1

    result = filter_dataset(sample_dataset(), replace(sample_filters(), origem="manual"))
    assert len(result.events) == 14
    assert result.instagram_metrics == []


def test_segment_and_service_filters_apply_to_events_and_leads():
    result = filter_dataset(
        sample_dataset(), replace(sample_filters(), segmento="microempresas")
    )
    assert result.events == []
    assert result.leads == []

    result = filter_dataset(
        sample_dataset(), replace(sample_filters(), service_type_slug="piscineiro")
    )
    assert result.events == []
    assert result.leads == []


def test_conversion_horizon_keeps_late_events_out_of_period_counts():
    dataset = sample_dataset()
    dataset.events.append({
        "id": "ev-late", "tipo": "deal_won", "ocorrido_em": "2026-12-29T12:00:00+00:00",
        "recebido_em": "2026-12-29T13:00:00+00:00", "origem": "api", "lead_id": None,
        "visit_id": None, "campaign_id": None, "post_id": None, "landing_page_id": None,
        "utm_content": None, "segmento": "autonomo", "tipo_servico": "eletricista",
        "propriedades": {},
    })
    result = filter_dataset(dataset, sample_filters())
    assert all(event["id"] != "ev-late" for event in result.events)

    result = filter_dataset(dataset, replace(sample_filters(), conversion_window_days=20))
    late = next(event for event in result.events if event["id"] == "ev-late")
    assert late["in_period"] is False


def test_commercial_role_is_scoped_to_own_leads():
    filters = sample_filters()
    scoped = DashboardRepository._scope(filters, principal("comercial"), "leads-vendas")
    assert scoped.responsavel_id == str(OWNER_ID)

    with pytest.raises(ApiError) as exc:
        DashboardRepository._scope(
            replace(filters, responsavel_id="11111111-1111-1111-1111-111111111111"),
            principal("comercial"),
            "leads-vendas",
        )
    assert exc.value.code == "FORBIDDEN_SCOPE"
