from __future__ import annotations

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.settings import Settings


def _setting_entries(funnel: dict[str, Any]) -> list[tuple[str, Any, str, str | None]]:
    entries = []
    for key, item in funnel["settings"].items():
        entries.append((key, item["value"], item.get("escopo", "geral"), item.get("descricao")))
    return entries


def seed(settings: Settings, dsn: str, force: bool = False) -> dict[str, int]:
    if not dsn:
        raise ValueError("DATABASE_URL nao configurado.")
    funnel = settings.funnel
    counts = {"settings": 0, "service_types": 0, "landing_pages": 0, "consents": 0, "benefits": 0, "users": 0}
    with psycopg.connect(dsn) as conn:
        for key, value, scope, description in _setting_entries(funnel):
            if force:
                conn.execute(
                    """
                    INSERT INTO app_setting (chave, valor, escopo, versao, descricao, alterado_por)
                    VALUES (%s, %s::jsonb, %s, 1, %s, 'bootstrap')
                    ON CONFLICT (chave) DO UPDATE
                      SET valor = EXCLUDED.valor,
                          versao = app_setting.versao + 1,
                          descricao = EXCLUDED.descricao,
                          alterado_por = 'bootstrap'
                    """,
                    (key, Jsonb(value), scope, description),
                )
                conn.execute(
                    """
                    INSERT INTO app_setting_history (chave, valor, versao, alterado_por)
                    SELECT chave, valor, versao, alterado_por FROM app_setting WHERE chave = %s
                    ON CONFLICT (chave, versao) DO NOTHING
                    """,
                    (key,),
                )
            else:
                inserted = conn.execute(
                    """
                    INSERT INTO app_setting (chave, valor, escopo, versao, descricao, alterado_por)
                    VALUES (%s, %s::jsonb, %s, 1, %s, 'bootstrap')
                    ON CONFLICT (chave) DO NOTHING
                    """,
                    (key, Jsonb(value), scope, description),
                )
                if inserted.rowcount:
                    conn.execute(
                        """
                        INSERT INTO app_setting_history (chave, valor, versao, alterado_por)
                        SELECT chave, valor, versao, alterado_por FROM app_setting WHERE chave = %s
                        """,
                        (key,),
                    )
            counts["settings"] += 1

        for item in funnel["service_types"]:
            conn.execute(
                """
                INSERT INTO service_type (slug, rotulo, ativa)
                VALUES (%s, %s, %s)
                ON CONFLICT (slug) DO NOTHING
                """,
                (item["slug"], item["label"], item.get("ativa", True)),
            )
            counts["service_types"] += 1

        for item in funnel["landing_pages"]:
            conn.execute(
                """
                INSERT INTO landing_page (slug, variante, headline, cta, status)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (slug) DO NOTHING
                """,
                (
                    item["slug"],
                    item["variante"],
                    item["headline"],
                    item["cta"],
                    "ativa" if item.get("ativa") else "rascunho",
                ),
            )
            counts["landing_pages"] += 1

        consent = funnel["consent"]
        conn.execute("UPDATE consent_version SET ativa = false WHERE ativa = true")
        conn.execute(
            """
            INSERT INTO consent_version (versao, texto, finalidades, url_politica, ativa)
            VALUES (%s, %s, %s::jsonb, %s, true)
            ON CONFLICT (versao) DO UPDATE
              SET ativa = true,
                  texto = EXCLUDED.texto,
                  finalidades = EXCLUDED.finalidades,
                  url_politica = EXCLUDED.url_politica
            """,
            (
                consent["versao"],
                consent["texto"],
                Jsonb(
                    {
                        "obrigatorias": consent["finalidades_obrigatorias"],
                        "opcionais": consent["finalidades_opcionais"],
                    }
                ),
                consent["url_politica"],
            ),
        )
        counts["consents"] += 1

        benefit = funnel["benefit"]
        conn.execute("UPDATE benefit_asset SET ativa = false WHERE slug = %s", (benefit["slug"],))
        conn.execute(
            """
            INSERT INTO benefit_asset (slug, titulo, url, versao, ativa)
            VALUES (%s, %s, %s, %s, true)
            ON CONFLICT (slug, versao) DO UPDATE
              SET ativa = true, titulo = EXCLUDED.titulo, url = EXCLUDED.url
            """,
            (benefit["slug"], benefit["titulo"], benefit["url"], benefit["versao"]),
        )
        counts["benefits"] += 1

        commercial = funnel["commercial"]
        conn.execute(
            """
            INSERT INTO app_user (external_subject, nome, email, role, ativa)
            VALUES (%s, %s, %s, 'comercial', true)
            ON CONFLICT (external_subject) DO NOTHING
            """,
            (commercial["external_subject"], commercial["nome"], commercial["email"]),
        )
        counts["users"] += 1
        conn.commit()
    return counts


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Semea configuracao inicial no banco.")
    parser.add_argument("--force", action="store_true", help="Atualiza valores e incrementa a versao.")
    args = parser.parse_args()
    settings = Settings.from_env()
    print(seed(settings, settings.database_url, args.force))


if __name__ == "__main__":
    main()
