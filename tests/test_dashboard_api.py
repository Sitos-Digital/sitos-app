from __future__ import annotations

import csv
import io
from uuid import UUID

import httpx
import pytest

from app.dashboard import DashboardDataset
from app.main import (
    app,
    get_dashboard_repository,
    get_principal,
    get_repository,
    get_settings,
)
from app.settings import Settings
from tests.dashboard_data import principal, sample_dataset
from tests.fakes import FakeRepository


class StaticDashboardRepository:
    def __init__(self, dataset: DashboardDataset) -> None:
        self.dataset = dataset

    def load(self, view, filters, principal):
        return self.dataset

    def upsert_metric(self, payload, principal):
        return UUID("d0000000-0000-0000-0000-000000000001"), True

    def insert_event(self, payload, key, principal):
        return UUID("d0000000-0000-0000-0000-000000000002"), True


@pytest.fixture
async def dashboard_client():
    settings = Settings.from_env()
    settings = settings.__class__(
        **{**settings.__dict__, "rate_limit_enabled": False}
    )
    state = {"principal": principal("admin")}
    fake = StaticDashboardRepository(sample_dataset())
    repository = FakeRepository(settings)

    async def settings_override() -> Settings:
        return settings

    async def repository_override() -> FakeRepository:
        return repository

    async def dashboard_repository_override() -> StaticDashboardRepository:
        return fake

    async def principal_override():
        return state["principal"]

    app.dependency_overrides[get_settings] = settings_override
    app.dependency_overrides[get_repository] = repository_override
    app.dependency_overrides[get_dashboard_repository] = dashboard_repository_override
    app.dependency_overrides[get_principal] = principal_override
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, state
    app.dependency_overrides.clear()


PERIOD = {"from": "2026-12-01", "to": "2026-12-14"}


@pytest.mark.anyio
async def test_dashboard_endpoint_returns_five_view_contract(dashboard_client):
    client, _ = dashboard_client
    response = await client.get("/v1/dashboard/visao-geral", params=PERIOD)

    assert response.status_code == 200
    body = response.json()
    assert body["visao"] == "visao-geral"
    assert body["window_start"] == "2026-12-01"
    assert body["generated_at"]
    assert body["rows"]
    assert all("numerador" in metric and "janela" in metric for row in body["rows"] for metric in row["metricas"])


@pytest.mark.anyio
async def test_export_uses_the_same_filters_and_values(dashboard_client):
    client, _ = dashboard_client
    params = {**PERIOD, "campaign_slug": "campanha-outubro"}
    json_response = await client.get("/v1/dashboard/visao-geral", params=params)
    csv_response = await client.get("/v1/dashboard/visao-geral/export", params=params)

    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(csv_response.text)))
    values = {row[8] for row in rows[1:]}
    displayed = {
        metric["valor"]
        for row in json_response.json()["rows"]
        for metric in row["metricas"]
    }
    assert values == displayed
    assert all("campanha-outubro" in row[4] for row in rows[1:])


@pytest.mark.anyio
async def test_dashboard_honors_role_gate_and_validation(dashboard_client):
    client, state = dashboard_client
    state["principal"] = principal("conteudo")

    forbidden = await client.get("/v1/dashboard/leads-vendas", params=PERIOD)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN_VIEW"

    state["principal"] = principal("admin")
    invalid = await client.get("/v1/dashboard/visao-geral", params={"from": "2026-12-14", "to": "2026-12-01"})
    assert invalid.status_code == 422
    unknown = await client.get("/v1/dashboard/inexistente", params=PERIOD)
    assert unknown.status_code == 404


@pytest.mark.anyio
async def test_manual_metric_import_is_role_gated(dashboard_client):
    client, state = dashboard_client
    state["principal"] = principal("conteudo")
    payload = {
        "post_shortcode": "POST123",
        "origem": "insights",
        "coletado_em": "2026-12-07T12:00:00+00:00",
        "alcance": 1000,
        "impressoes": 3000,
        "cliques_link": 120,
    }

    allowed = await client.post("/v1/instagram-metrics", json=payload)
    assert allowed.status_code == 201
    assert allowed.json()["origem"] == "insights"

    state["principal"] = principal("landing")
    forbidden = await client.post("/v1/instagram-metrics", json=payload)
    assert forbidden.status_code == 403

    invalid = await client.post("/v1/instagram-metrics", json={**payload, "origem": "pixel"})
    assert invalid.status_code == 422
