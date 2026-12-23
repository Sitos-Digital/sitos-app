from __future__ import annotations

import os
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.auth import Principal
from app.bootstrap import seed
from app.dashboard import build_report, parse_filters, render_csv
from app.dashboard_repository import DashboardRepository
from app.migrate import migrate
from app.privacy import eliminate_lead, reapply_tombstones
from app.repository import PostgresRepository
from app.schemas import PrivacyEliminationIn
from app.settings import Settings

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="DATABASE_URL não configurado para integração PostgreSQL"
)

EMAIL = "titular.integracao@example.com"
EMAIL_KEY = f"email:{EMAIL}"


def _fetch_one(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()


@pytest.fixture
def integration():
    dsn = os.environ["DATABASE_URL"]
    settings = Settings.from_env()
    migrate(dsn)
    seed(settings, dsn, force=True)
    lead_id = uuid4()
    visit_id = uuid4()
    admin_id = uuid4()
    privacy_id = uuid4()
    consent_id = uuid4()
    moment = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.transaction():
            landing = _fetch_one(
                conn,
                "SELECT id FROM landing_page WHERE slug = %s LIMIT 1",
                (settings.funnel["landing_pages"][0]["slug"],),
            )
            service = _fetch_one(
                conn, "SELECT id FROM service_type WHERE slug = 'eletricista' LIMIT 1"
            )
            conn.execute(
                """
                INSERT INTO app_user (id, external_subject, nome, role, ativa)
                VALUES (%s, %s, %s, %s, true)
                ON CONFLICT (external_subject) DO UPDATE SET role = EXCLUDED.role, ativa = true
                """,
                (admin_id, "integration-admin", "Admin integração", "admin"),
            )
            conn.execute(
                """
                INSERT INTO app_user (id, external_subject, nome, role, ativa)
                VALUES (%s, %s, %s, %s, true)
                ON CONFLICT (external_subject) DO UPDATE SET role = EXCLUDED.role, ativa = true
                """,
                (privacy_id, "integration-privacidade", "Privacidade integração", "privacidade"),
            )
            admin_id = _fetch_one(
                conn, "SELECT id FROM app_user WHERE external_subject = %s",
                ("integration-admin",),
            )["id"]
            privacy_id = _fetch_one(
                conn, "SELECT id FROM app_user WHERE external_subject = %s",
                ("integration-privacidade",),
            )["id"]
            conn.execute(
                """
                INSERT INTO consent_version (id, versao, texto, finalidades, url_politica, ativa)
                VALUES (%s, %s, %s, %s::jsonb, %s, true)
                ON CONFLICT (versao) DO UPDATE SET ativa = true
                """,
                (
                    consent_id,
                    f"integration.v1.{lead_id}",
                    "Consentimento de integração",
                    Jsonb({
                        "obrigatorias": ["atendimento", "material_gastos"],
                        "opcionais": ["contato_comercial"],
                    }),
                    "/privacidade",
                ),
            )
            conn.execute(
                """
                INSERT INTO lead (
                  id, nome, email, email_key, visit_id, dedup_scope_key, segmento,
                  service_type_id, porte_equipe, landing_page_id, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    lead_id, "Titular Integração", EMAIL, EMAIL_KEY, visit_id,
                    f"integration:{lead_id}", "autonomo", service["id"], 1, landing["id"], moment,
                ),
            )
            conn.execute(
                """
                INSERT INTO consent_log
                  (lead_id, consent_version_id, finalidades, aceito_em, origem_minimizada)
                VALUES (%s, %s, %s::jsonb, %s, 'landing')
                """,
                (
                    lead_id, consent_id,
                    Jsonb(["atendimento", "material_gastos", "contato_comercial"]), moment,
                ),
            )
            conn.execute(
                """
                INSERT INTO event (
                  tipo, ocorrido_em, origem, lead_id, visit_id, landing_page_id,
                  propriedades, chave_idempotencia
                ) VALUES ('lead_created', %s, 'api', %s, %s, %s, %s::jsonb, %s)
                """,
                (moment, lead_id, visit_id, landing["id"], Jsonb({"integration": True}), f"evt-{lead_id}"),
            )
            conn.execute(
                """
                INSERT INTO capture_request
                  (chave_idempotencia, fingerprint, status, lead_id, resposta, expira_em)
                VALUES (%s, %s, 'concluida', %s, %s::jsonb, %s)
                """,
                (f"cap-{lead_id}", "fingerprint", lead_id, Jsonb({"lead_id": str(lead_id)}), moment),
            )
            conn.execute(
                "INSERT INTO commercial_notification (lead_id, status) VALUES (%s, 'pendente')",
                (lead_id,),
            )
            conn.execute(
                "INSERT INTO opportunity (lead_id, etapa) VALUES (%s, 'qualificado')",
                (lead_id,),
            )

    yield {
        "dsn": dsn,
        "settings": settings,
        "lead_id": lead_id,
        "visit_id": visit_id,
        "admin": Principal(subject="integration-admin", role="admin", user_id=admin_id),
        "privacy": Principal(
            subject="integration-privacidade", role="privacidade", user_id=privacy_id
        ),
        "moment": moment,
    }

    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            conn.execute("DELETE FROM privacy_audit_log")
            conn.execute("DELETE FROM privacy_tombstone")
            conn.execute("DELETE FROM privacy_request")
            conn.execute("DELETE FROM opportunity")
            conn.execute("DELETE FROM commercial_notification")
            conn.execute("DELETE FROM event")
            conn.execute("DELETE FROM capture_request")
            conn.execute("DELETE FROM consent_log")
            conn.execute("DELETE FROM lead WHERE id = %s", (lead_id,))


def _dashboard_csv(integration, role_principal):
    repository = DashboardRepository(PostgresRepository(integration["dsn"]))
    filters = parse_filters(
        date(2026, 12, 1),
        date(2026, 12, 14),
        conversion_window_days=int(integration["settings"].setting("FUNNEL_CONVERSION_WINDOW_DAYS")),
        min_denominator=int(integration["settings"].setting("MIN_DENOMINATOR")),
    )
    report = build_report(
        "leads-vendas", repository.load("leads-vendas", filters, role_principal),
        filters, role_principal,
    )
    return report, render_csv(report)


def test_elimination_removes_lead_from_sql_dashboard_csv_and_reapplies_on_restore(integration):
    dsn = integration["dsn"]
    lead_id = integration["lead_id"]
    repository = PostgresRepository(dsn)

    before_report, before_csv = _dashboard_csv(integration, integration["admin"])
    assert str(lead_id) in str(before_report)
    assert EMAIL in before_csv

    result = eliminate_lead(
        repository, lead_id, PrivacyEliminationIn(), integration["privacy"], integration["settings"]
    )
    assert result["code"] == "LEAD_ELIMINADO"

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        counts = {
            table: _fetch_one(
                conn,
                f"SELECT count(*) AS total FROM {table} WHERE {'id' if table == 'lead' else 'lead_id'} = %s",
                (lead_id,),
            )["total"]
            for table in (
                "consent_log", "event", "capture_request", "commercial_notification",
                "opportunity", "lead",
            )
        }
        assert set(counts.values()) == {0}
        request = _fetch_one(
            conn,
            "SELECT lead_id, status, resultado, titular_hash FROM privacy_request WHERE id = %s",
            (UUID(result["request_id"]),),
        )
        assert request["lead_id"] is None
        assert request["status"] == "concluido"
        assert request["resultado"] == "ELIMINADO"
        assert request["titular_hash"]
        audit = _fetch_one(
            conn, "SELECT count(*) AS total FROM privacy_audit_log WHERE acao = 'LEAD_ELIMINADO'"
        )
        assert audit["total"] >= 1
        tombstone = _fetch_one(
            conn, "SELECT reaplicado_em FROM privacy_tombstone WHERE titular_hash = %s",
            (request["titular_hash"],),
        )
        assert tombstone["reaplicado_em"] is None

    after_report, after_csv = _dashboard_csv(integration, integration["admin"])
    assert str(lead_id) not in str(after_report)
    assert EMAIL not in after_csv

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.transaction():
            landing = _fetch_one(
                conn,
                "SELECT id FROM landing_page WHERE slug = %s LIMIT 1",
                (integration["settings"].funnel["landing_pages"][0]["slug"],),
            )
            service = _fetch_one(
                conn, "SELECT id FROM service_type WHERE slug = 'eletricista' LIMIT 1"
            )
            conn.execute(
                """
                INSERT INTO lead (
                  id, nome, email, email_key, visit_id, dedup_scope_key, segmento,
                  service_type_id, porte_equipe, landing_page_id, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    lead_id, "Titular Restaurado", EMAIL, EMAIL_KEY, integration["visit_id"],
                    f"integration-restore:{lead_id}", "autonomo", service["id"], 1, landing["id"],
                    integration["moment"],
                ),
            )

    assert reapply_tombstones(repository, integration["settings"]) == 1
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        assert _fetch_one(conn, "SELECT count(*) AS total FROM lead WHERE id = %s", (lead_id,))["total"] == 0
        assert _fetch_one(
            conn,
            "SELECT count(*) AS total FROM privacy_audit_log WHERE acao = 'BACKUP_RESTAURADO_REAPLICADO'",
        )["total"] >= 1
