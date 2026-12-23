from __future__ import annotations

import csv
import io

from app.dashboard import build_report, render_csv
from tests.dashboard_data import principal, sample_dataset, sample_filters


def _report() -> dict:
    return {
        "visao": "visao-geral",
        "titulo": "Visão geral",
        "papel": "admin",
        "filtros": {"from": "2026-12-01", "to": "2026-12-14"},
        "window_start": "2026-12-01",
        "window_end": "2026-12-14",
        "generated_at": "2026-12-22T12:00:00+00:00",
        "ultima_atualizacao": "2026-12-22T11:00:00+00:00",
        "rows": [{
            "dimensoes": {"campanha": " campanha, com aspas \" e quebra\nlinha"},
            "metricas": [{
                "codigo": "formula",
                "rotulo": "Fórmula",
                "valor": "=SOMA(A1)",
                "numerador": 1,
                "denominador": 2,
                "janela": "2026-12-01..2026-12-14",
                "status": "ok",
                "ultima_atualizacao": "2026-12-22T11:00:00+00:00",
                "origem": "insights",
                "coletado_em": "2026-12-07T12:00:00+00:00",
                "acao": "acao",
                "observacao": "sem pixel",
            }],
        }],
    }


def test_csv_uses_crlf_header_escaping_and_neutralizes_formulas():
    content = render_csv(_report())

    assert "\r\n" in content
    assert "\n" not in content.replace("\r\n", "")
    assert content.startswith("visao,window_start,window_end,generated_at,filtros")
    assert "'=SOMA(A1)" in content
    rows = list(csv.reader(io.StringIO(content)))
    assert rows[1][8] == "'=SOMA(A1)"
    assert "\\n" in rows[1][5]
    assert '"' in rows[1][5]


def test_csv_matches_the_numbers_displayed_in_the_report():
    report = build_report("visao-geral", sample_dataset(), sample_filters(), principal())
    content = render_csv(report)
    rows = list(csv.reader(io.StringIO(content)))

    assert len(rows) == 1 + sum(len(row.get("metricas", []) or [{}]) for row in report["rows"])
    rendered = {(row[6], row[8], row[9], row[10]) for row in rows[1:]}
    for display_row in report["rows"]:
        for metric in display_row["metricas"]:
            numerator = "" if metric["numerador"] is None else str(metric["numerador"])
            denominator = "" if metric["denominador"] is None else str(metric["denominador"])
            assert (metric["codigo"], metric["valor"], numerator, denominator) in rendered


def test_csv_includes_window_provenance_and_filters():
    report = build_report("publicacoes-campanhas", sample_dataset(), sample_filters(), principal())
    rows = list(csv.reader(io.StringIO(render_csv(report))))
    header = rows[0]
    index = {name: position for position, name in enumerate(header)}
    reach = next(row for row in rows[1:] if row[index["metrica"]] == "alcance")

    assert reach[index["window_start"]] == "2026-12-01"
    assert reach[index["window_end"]] == "2026-12-14"
    assert reach[index["origem"]] == "insights"
    assert reach[index["coletado_em"]].startswith("2026-12-07")
    assert "conversion_window_days" in reach[index["filtros"]]
