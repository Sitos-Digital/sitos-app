from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable
from uuid import UUID
from zoneinfo import ZoneInfo

from app.errors import ApiError, validation_error

VIEWS = {
    "visao-geral": "Visão geral",
    "publicacoes-campanhas": "Publicações e campanhas",
    "landing-pages": "Landing pages",
    "leads-vendas": "Leads e vendas",
    "lembretes-manutencao": "Lembretes e manutenção",
}

VIEW_ROLES = {
    "visao-geral": {"admin", "comercial", "conteudo", "landing", "produto"},
    "publicacoes-campanhas": {"admin", "conteudo"},
    "landing-pages": {"admin", "landing"},
    "leads-vendas": {"admin", "comercial"},
    "lembretes-manutencao": {"admin", "produto"},
}

STAGE_EVENTS = {
    "lead_created": "lead_created",
    "qualificado": "lead_qualified",
    "demo": "demo_booked",
    "proposta": "proposal_sent",
    "ganho": "deal_won",
    "perdido": "deal_lost",
}

CONVERSION_STEPS = (
    ("lead_created", "lead_qualified", "Lead → qualificado", "lead_id"),
    ("lead_qualified", "demo_booked", "Qualificado → demonstração", "lead_id"),
    ("demo_booked", "proposal_sent", "Demonstração → proposta", "lead_id"),
    ("proposal_sent", "deal_won", "Proposta → fechamento", "lead_id"),
)

PRODUCT_EVENT_TYPES = {
    "maintenance_rule_created",
    "reminder_scheduled",
    "reminder_sent",
    "maintenance_confirmed",
    "maintenance_rescheduled",
}

ELIGIBLE_ATTRIBUTION_EVENTS = {
    "landing_view",
    "form_start",
    "lead_created",
    "lead_qualified",
    "demo_booked",
    "proposal_sent",
    "deal_won",
}


@dataclass(frozen=True)
class DashboardFilters:
    start: date
    end: date
    campaign_slug: str | None = None
    post_shortcode: str | None = None
    landing_page_slug: str | None = None
    utm_content: str | None = None
    segmento: str | None = None
    service_type_slug: str | None = None
    origem: str | None = None
    responsavel_id: str | None = None
    etapa: str | None = None
    conversion_window_days: int = 14
    min_denominator: int = 30
    business_tz: str = "America/Sao_Paulo"

    @property
    def horizon(self) -> date:
        return self.end + timedelta(days=self.conversion_window_days)

    def as_dict(self) -> dict[str, Any]:
        return {
            "from": self.start.isoformat(),
            "to": self.end.isoformat(),
            "campaign_slug": self.campaign_slug,
            "post_shortcode": self.post_shortcode,
            "landing_page_slug": self.landing_page_slug,
            "utm_content": self.utm_content,
            "segmento": self.segmento,
            "service_type_slug": self.service_type_slug,
            "origem": self.origem,
            "responsavel_id": self.responsavel_id,
            "etapa": self.etapa,
            "conversion_window_days": self.conversion_window_days,
            "min_denominator": self.min_denominator,
        }


@dataclass
class DashboardDataset:
    events: list[dict[str, Any]] = field(default_factory=list)
    leads: list[dict[str, Any]] = field(default_factory=list)
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    posts: list[dict[str, Any]] = field(default_factory=list)
    landing_pages: list[dict[str, Any]] = field(default_factory=list)
    service_types: list[dict[str, Any]] = field(default_factory=list)
    instagram_metrics: list[dict[str, Any]] = field(default_factory=list)
    opportunities: list[dict[str, Any]] = field(default_factory=list)
    stage_history: list[dict[str, Any]] = field(default_factory=list)
    maintenance_configs: list[dict[str, Any]] = field(default_factory=list)
    maintenance_rules: list[dict[str, Any]] = field(default_factory=list)
    reminders: list[dict[str, Any]] = field(default_factory=list)
    app_users: list[dict[str, Any]] = field(default_factory=list)


def parse_filters(
    start: date,
    end: date,
    *,
    campaign_slug: str | None = None,
    post_shortcode: str | None = None,
    landing_page_slug: str | None = None,
    utm_content: str | None = None,
    segmento: str | None = None,
    service_type_slug: str | None = None,
    origem: str | None = None,
    responsavel_id: str | None = None,
    etapa: str | None = None,
    conversion_window_days: int = 14,
    min_denominator: int = 30,
    business_tz: str = "America/Sao_Paulo",
) -> DashboardFilters:
    field_errors: dict[str, str] = {}
    if end < start:
        field_errors["to"] = "A data final não pode ser anterior à inicial."
    if conversion_window_days < 0 or conversion_window_days > 365:
        field_errors["FUNNEL_CONVERSION_WINDOW_DAYS"] = "Janela de conversão inválida."
    if min_denominator < 1:
        field_errors["MIN_DENOMINATOR"] = "Denominador mínimo deve ser positivo."
    if origem and origem not in {"insights", "manual", "landing", "api", "system", "import"}:
        field_errors["origem"] = "Origem desconhecida."
    if etapa and etapa not in STAGE_EVENTS:
        field_errors["etapa"] = "Etapa desconhecida."
    if responsavel_id:
        try:
            responsavel_id = str(UUID(responsavel_id))
        except ValueError:
            field_errors["responsavel_id"] = "UUID inválido."
    try:
        ZoneInfo(business_tz)
    except Exception:
        field_errors["BUSINESS_TZ"] = "Fuso horário desconhecido."
    if field_errors:
        raise validation_error(field_errors)
    return DashboardFilters(
        start=start,
        end=end,
        campaign_slug=campaign_slug or None,
        post_shortcode=post_shortcode or None,
        landing_page_slug=landing_page_slug or None,
        utm_content=utm_content or None,
        segmento=segmento or None,
        service_type_slug=service_type_slug or None,
        origem=origem or None,
        responsavel_id=responsavel_id,
        etapa=etapa or None,
        conversion_window_days=conversion_window_days,
        min_denominator=min_denominator,
        business_tz=business_tz,
    )


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _business_date(value: Any, timezone_name: str) -> date | None:
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    return parsed.astimezone(ZoneInfo(timezone_name)).date()


def _end_of_day(value: date, timezone_name: str) -> datetime:
    return datetime.combine(value, time.max, tzinfo=ZoneInfo(timezone_name))


def _iso(value: Any) -> str | None:
    parsed = _parse_datetime(value)
    return parsed.isoformat() if parsed else None


def _text(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "sim" if value else "não"
    return str(value)


def _metric(
    code: str,
    label: str,
    value: str,
    action: str,
    *,
    numerator: int | float | None = None,
    denominator: int | float | None = None,
    window: str | None = None,
    status: str = "ok",
    updated_at: str | None = None,
    origin: str | None = None,
    collected_at: str | None = None,
    note: str | None = None,
    percent: float | None = None,
) -> dict[str, Any]:
    return {
        "codigo": code,
        "rotulo": label,
        "valor": value,
        "percentual": percent,
        "numerador": numerator,
        "denominador": denominator,
        "janela": window,
        "status": status,
        "ultima_atualizacao": updated_at,
        "origem": origin,
        "coletado_em": collected_at,
        "acao": action,
        "observacao": note,
    }


def count_metric(
    code: str,
    label: str,
    count: int,
    action: str,
    *,
    window: str,
    updated_at: str | None = None,
    note: str | None = None,
    status: str = "ok",
) -> dict[str, Any]:
    return _metric(
        code,
        label,
        str(count),
        action,
        numerator=count,
        window=window,
        status=status,
        updated_at=updated_at,
        note=note,
    )


def rate_metric(
    code: str,
    label: str,
    numerator: int,
    denominator: int,
    action: str,
    *,
    window: str,
    min_denominator: int,
    updated_at: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    if denominator == 0:
        status = "sem_denominador"
        value = "—"
        percent = None
    elif denominator < min_denominator:
        status = "inconclusivo"
        value = "—"
        percent = None
    else:
        status = "ok"
        percent = round(100.0 * numerator / denominator, 1)
        value = f"{percent:.1f}%"
    return _metric(
        code,
        label,
        value,
        action,
        numerator=numerator,
        denominator=denominator,
        window=window,
        status=status,
        updated_at=updated_at,
        note=note,
        percent=percent,
    )


def _index(rows: Iterable[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    return {str(row[key]): row for row in rows if row.get(key) is not None}


def _slug_by_id(rows: Iterable[dict[str, Any]], id_key: str = "id", slug_key: str = "slug") -> dict[str, str]:
    return {str(row[id_key]): str(row[slug_key]) for row in rows if row.get(id_key) is not None}


def _event_slug(event: dict[str, Any], lookups: dict[str, dict[str, str]], field_name: str) -> str | None:
    event_key = { 
        "campaign_slug": "campaign_id",
        "post_shortcode": "post_id",
        "landing_page_slug": "landing_page_id",
    }[field_name]
    value = event.get(field_name) or lookups[field_name].get(str(event.get(event_key)), None)
    return str(value) if value else None


def _build_lookups(dataset: DashboardDataset) -> dict[str, Any]:
    campaigns = _index(dataset.campaigns, "id")
    posts = _index(dataset.posts, "id")
    landings = _index(dataset.landing_pages, "id")
    leads = _index(dataset.leads, "id")
    services = _index(dataset.service_types, "id")
    return {
        "campaigns": campaigns,
        "posts": posts,
        "landings": landings,
        "leads": leads,
        "services": services,
        "campaign_slug": _slug_by_id(dataset.campaigns),
        "post_shortcode": _slug_by_id(dataset.posts, "id", "shortcode"),
        "landing_page_slug": _slug_by_id(dataset.landing_pages),
        "service_type_slug": _slug_by_id(dataset.service_types),
        "lead_service": {
            lead_id: _text(row.get("service_type_slug")) for lead_id, row in leads.items()
        },
    }


def _event_matches(event: dict[str, Any], filters: DashboardFilters, lookups: dict[str, Any]) -> bool:
    business_day = _business_date(event.get("ocorrido_em"), filters.business_tz)
    if business_day is None or business_day < filters.start or business_day > filters.horizon:
        return False
    lead = lookups["leads"].get(str(event.get("lead_id")), {}) if event.get("lead_id") else {}
    if filters.campaign_slug and _event_slug(event, lookups, "campaign_slug") != filters.campaign_slug:
        return False
    if filters.post_shortcode and _event_slug(event, lookups, "post_shortcode") != filters.post_shortcode:
        return False
    if filters.landing_page_slug and _event_slug(event, lookups, "landing_page_slug") != filters.landing_page_slug:
        return False
    if filters.utm_content and event.get("utm_content") != filters.utm_content:
        return False
    segment = event.get("segmento") or lead.get("segmento")
    if filters.segmento and segment != filters.segmento:
        return False
    service = event.get("tipo_servico") or lead.get("service_type_slug")
    if filters.service_type_slug and service != filters.service_type_slug:
        return False
    if filters.origem and filters.origem not in {"insights", "manual"} and event.get("origem") != filters.origem:
        return False
    if filters.responsavel_id:
        responsible = str(lead.get("responsavel_id") or event.get("ator_id") or "")
        if responsible != filters.responsavel_id:
            return False
    if filters.etapa and event.get("tipo") != STAGE_EVENTS.get(filters.etapa, filters.etapa):
        return False
    return True


def _lead_matches(lead: dict[str, Any], filters: DashboardFilters, lookups: dict[str, Any]) -> bool:
    created = _business_date(lead.get("created_at"), filters.business_tz)
    if created is None or created < filters.start or created > filters.end:
        return False
    if filters.campaign_slug and lookups["campaign_slug"].get(str(lead.get("campaign_id"))) != filters.campaign_slug:
        return False
    if filters.post_shortcode and lookups["post_shortcode"].get(str(lead.get("post_id"))) != filters.post_shortcode:
        return False
    if filters.landing_page_slug and lookups["landing_page_slug"].get(str(lead.get("landing_page_id"))) != filters.landing_page_slug:
        return False
    if filters.utm_content and lead.get("utm_content") != filters.utm_content:
        return False
    if filters.segmento and lead.get("segmento") != filters.segmento:
        return False
    if filters.service_type_slug and lead.get("service_type_slug") != filters.service_type_slug:
        return False
    if filters.responsavel_id and str(lead.get("responsavel_id") or "") != filters.responsavel_id:
        return False
    if filters.etapa and lead.get("status") != filters.etapa and lead.get("etapa") != filters.etapa:
        return False
    return True


def _post_matches(post: dict[str, Any], filters: DashboardFilters, lookups: dict[str, Any]) -> bool:
    published = _business_date(post.get("publicado_em"), filters.business_tz)
    if published is None or published < filters.start or published > filters.end:
        return False
    if filters.campaign_slug and lookups["campaign_slug"].get(str(post.get("campaign_id"))) != filters.campaign_slug:
        return False
    if filters.post_shortcode and post.get("shortcode") != filters.post_shortcode:
        return False
    return True


def _metric_matches(metric: dict[str, Any], filters: DashboardFilters, lookups: dict[str, Any]) -> bool:
    collected = _parse_datetime(metric.get("coletado_em"))
    if collected is None or collected > _end_of_day(filters.end, filters.business_tz):
        return False
    if filters.origem and metric.get("origem") != filters.origem:
        return False
    if filters.post_shortcode and lookups["post_shortcode"].get(str(metric.get("post_id"))) != filters.post_shortcode:
        return False
    if filters.campaign_slug:
        post = lookups["posts"].get(str(metric.get("post_id")), {})
        if lookups["campaign_slug"].get(str(post.get("campaign_id"))) != filters.campaign_slug:
            return False
    return True


def filter_dataset(dataset: DashboardDataset, filters: DashboardFilters) -> DashboardDataset:
    lookups = _build_lookups(dataset)
    filtered_events = [event for event in dataset.events if _event_matches(event, filters, lookups)]
    filtered_leads = [lead for lead in dataset.leads if _lead_matches(lead, filters, lookups)]
    period_event_ids = {
        str(event.get("id"))
        for event in filtered_events
        if filters.start <= _business_date(event.get("ocorrido_em"), filters.business_tz) <= filters.end
    }
    lead_lookups = _build_lookups(replace(dataset, leads=filtered_leads))
    filtered_lead_ids = set(lead_lookups["leads"])
    return DashboardDataset(
        events=[dict(event, in_period=str(event.get("id")) in period_event_ids) for event in filtered_events],
        leads=filtered_leads,
        campaigns=list(dataset.campaigns),
        posts=[post for post in dataset.posts if _post_matches(post, filters, lookups)],
        landing_pages=list(dataset.landing_pages),
        service_types=list(dataset.service_types),
        instagram_metrics=[metric for metric in dataset.instagram_metrics if _metric_matches(metric, filters, lookups)],
        opportunities=[
            opportunity for opportunity in dataset.opportunities
            if str(opportunity.get("lead_id")) in filtered_lead_ids
        ],
        stage_history=list(dataset.stage_history),
        maintenance_configs=[
            config for config in dataset.maintenance_configs
            if str(config.get("lead_id")) in filtered_lead_ids
        ],
        maintenance_rules=[
            rule for rule in dataset.maintenance_rules
            if str(rule.get("lead_id")) in filtered_lead_ids
        ],
        reminders=list(dataset.reminders),
        app_users=list(dataset.app_users),
    )


def _period_events(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event for event in events if event.get("in_period")]


def _distinct(events: Iterable[dict[str, Any]], key: str) -> int:
    return len({str(event[key]) for event in events if event.get(key) is not None})


def _first_by_key(
    events: Iterable[dict[str, Any]],
    types: set[str],
    key: str,
) -> dict[str, datetime]:
    result: dict[str, datetime] = {}
    for event in sorted(events, key=lambda item: _parse_datetime(item.get("ocorrido_em")) or datetime.min.replace(tzinfo=timezone.utc)):
        if event.get("tipo") not in types or event.get(key) is None:
            continue
        moment = _parse_datetime(event.get("ocorrido_em"))
        if moment is None:
            continue
        identifier = str(event[key])
        if identifier not in result:
            result[identifier] = moment
    return result


def _cohort(
    entry_events: Iterable[dict[str, Any]],
    conversion_events: Iterable[dict[str, Any]],
    key: str,
    window_days: int,
) -> tuple[int, int]:
    entries = _first_by_key(entry_events, {event.get("tipo") for event in entry_events if event.get("tipo")}, key)
    conversions = _first_by_key(conversion_events, {event.get("tipo") for event in conversion_events if event.get("tipo")}, key)
    converted = 0
    for identifier, entered_at in entries.items():
        converted_at = conversions.get(identifier)
        if converted_at and entered_at <= converted_at <= entered_at + timedelta(days=window_days):
            converted += 1
    return converted, len(entries)


def _last_update(events: Iterable[dict[str, Any]]) -> str | None:
    values = [
        _parse_datetime(event.get("recebido_em")) or _parse_datetime(event.get("ocorrido_em"))
        for event in events
    ]
    moments = [value for value in values if value]
    return max(moments).isoformat() if moments else None


def _window(filters: DashboardFilters, cohort: str | None = None) -> str:
    base = f"{filters.start.isoformat()}..{filters.end.isoformat()} ({filters.business_tz})"
    if cohort:
        return f"{base}; coorte: {cohort}; conversão até +{filters.conversion_window_days}d"
    return base


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * fraction)))
    return ordered[index]


def _attribution_coverage(events: list[dict[str, Any]]) -> tuple[int, int]:
    eligible = [event for event in events if event.get("tipo") in ELIGIBLE_ATTRIBUTION_EVENTS]
    complete = [
        event for event in eligible
        if event.get("campaign_id") and event.get("post_id") and event.get("landing_page_id")
    ]
    return len(complete), len(eligible)


def _attribution_metric(events: list[dict[str, Any]], filters: DashboardFilters, updated: str | None) -> dict[str, Any]:
    numerator, denominator = _attribution_coverage(_period_events(events))
    return rate_metric(
        "cobertura_atribuicao",
        "Cobertura de atribuição",
        numerator,
        denominator,
        "Corrigir links e UTMs quando a cobertura cair.",
        window=_window(filters, "eventos elegíveis"),
        min_denominator=filters.min_denominator,
        updated_at=updated,
    )


def _response_time_metrics(dataset: DashboardDataset, filters: DashboardFilters, updated: str | None) -> list[dict[str, Any]]:
    durations: list[float] = []
    for lead in dataset.leads:
        created = _parse_datetime(lead.get("created_at"))
        answered = _parse_datetime(lead.get("primeira_resposta_em"))
        if created and answered and answered >= created:
            durations.append((answered - created).total_seconds() / 3600)
    metrics = []
    for code, label, fraction in (("p50_resposta", "Tempo até primeira resposta — p50", 0.5), ("p90_resposta", "p90", 0.9)):
        value = _percentile(durations, fraction)
        metrics.append(
            _metric(
                code,
                label,
                f"{value:.1f} h" if value is not None else "—",
                "Ajustar escala e alerta comercial.",
                numerator=len(durations),
                window=_window(filters, "leads criados no período com primeira resposta"),
                status="ok" if value is not None else "sem_denominador",
                updated_at=updated,
            )
        )
    return metrics


def _build_overview(dataset: DashboardDataset, filters: DashboardFilters, updated: str | None) -> list[dict[str, Any]]:
    events = dataset.events
    period = _period_events(events)
    metrics = [
        count_metric(
            "visitas", "Visitas", _distinct(period, "visit_id"),
            "Comparar volume de topo de funil entre períodos.",
            window=_window(filters), updated_at=updated,
        ),
        count_metric(
            "leads", "Leads", _distinct(period, "lead_id"),
            "Avaliar volume de captura.",
            window=_window(filters), updated_at=updated,
        ),
    ]
    lead_created = [event for event in period if event.get("tipo") == "lead_created"]
    for stage, label in (("qualificado", "Qualificados"), ("demo", "Demonstrações"), ("proposta", "Propostas"), ("ganho", "Vendas")):
        event_type = STAGE_EVENTS[stage]
        entries = _first_by_key(lead_created, {"lead_created"}, "lead_id")
        conversions = _first_by_key([event for event in events if event.get("tipo") == event_type], {event_type}, "lead_id")
        numerator = sum(
            1 for lead_id, entered in entries.items()
            if lead_id in conversions and entered <= conversions[lead_id] <= entered + timedelta(days=filters.conversion_window_days)
        )
        denominator = len(entries)
        metrics.append(
            count_metric(
                f"total_{stage}", label, numerator,
                "Localizar gargalo entre captura e etapa comercial.",
                window=_window(filters, f"lead_created → {event_type}"),
                updated_at=updated,
                note=f"Denominador da coorte: {denominator}",
            )
        )
    visit_entries = [event for event in period if event.get("tipo") == "landing_view"]
    lead_events = [event for event in events if event.get("tipo") == "lead_created"]
    landing_num, landing_den = _cohort(visit_entries, lead_events, "visit_id", filters.conversion_window_days)
    metrics.append(
        rate_metric(
            "landing_para_lead", "Landing → lead", landing_num, landing_den,
            "Ajustar landing e CTA.", window=_window(filters, "landing_view → lead_created"),
            min_denominator=filters.min_denominator, updated_at=updated,
        )
    )
    for entry_type, conversion_type, label, key in CONVERSION_STEPS:
        numerator, denominator = _cohort(
            [event for event in period if event.get("tipo") == entry_type],
            [event for event in events if event.get("tipo") == conversion_type],
            key,
            filters.conversion_window_days,
        )
        metrics.append(
            rate_metric(
                f"{entry_type}_para_{conversion_type}", label, numerator, denominator,
                "Revisar regra de score, demo, proposta ou acompanhamento.",
                window=_window(filters, f"{entry_type} → {conversion_type}"),
                min_denominator=filters.min_denominator, updated_at=updated,
            )
        )
    metrics.extend(_response_time_metrics(dataset, filters, updated))
    metrics.append(_attribution_metric(events, filters, updated))
    return [{"dimensoes": {"visao": "Funil completo"}, "metricas": metrics}]


def _event_campaign_slug(event: dict[str, Any], lookups: dict[str, Any]) -> str:
    return _event_slug(event, lookups, "campaign_slug") or "sem-campanha"


def _event_post_shortcode(event: dict[str, Any], lookups: dict[str, Any]) -> str:
    return _event_slug(event, lookups, "post_shortcode") or "sem-post"


def _snapshot_metric(
    snapshots: list[dict[str, Any]],
    code: str,
    label: str,
    field: str,
    action: str,
    window: str,
) -> dict[str, Any]:
    if not snapshots:
        return _metric(
            code, label, "sem coleta", action, window=window, status="sem_coleta",
            note="Nenhum snapshot com coletado_em dentro da janela.",
        )
    latest = max(snapshots, key=lambda item: _parse_datetime(item.get("coletado_em")) or datetime.min.replace(tzinfo=timezone.utc))
    return _metric(
        code,
        label,
        str(latest.get(field, 0)),
        action,
        numerator=latest.get(field, 0),
        window=window,
        origin=latest.get("origem"),
        collected_at=_iso(latest.get("coletado_em")),
        note="Snapshot manual; valores não são somados.",
    )


def _build_publications(dataset: DashboardDataset, filters: DashboardFilters, updated: str | None) -> list[dict[str, Any]]:
    lookups = _build_lookups(dataset)
    period = _period_events(dataset.events)
    keys: dict[tuple[str, str, str], None] = {}
    for post in dataset.posts:
        keys[(
            lookups["campaign_slug"].get(str(post.get("campaign_id")), "sem-campanha"),
            str(post.get("shortcode")),
            str(post.get("variante") or ""),
        )] = None
    for event in period:
        keys[(_event_campaign_slug(event, lookups), _event_post_shortcode(event, lookups), str(event.get("utm_content") or ""))] = None
    rows = []
    for campaign_slug, shortcode, utm_content in sorted(keys):
        group_events = [
            event for event in dataset.events
            if _event_campaign_slug(event, lookups) == campaign_slug
            and _event_post_shortcode(event, lookups) == shortcode
            and str(event.get("utm_content") or "") == utm_content
        ]
        group_period = _period_events(group_events)
        post_row = next((post for post in dataset.posts if str(post.get("shortcode")) == shortcode), {})
        snapshots = [
            metric for metric in dataset.instagram_metrics
            if str(metric.get("post_id")) == str(post_row.get("id"))
        ]
        window = _window(filters, "snapshot mais recente até o fim do período")
        metrics = [
            _snapshot_metric(snapshots, "alcance", "Alcance", "alcance", "Ajustar tema e criativo.", window),
            _snapshot_metric(snapshots, "impressoes", "Impressões", "impressoes", "Ajustar formato e distribuição.", window),
            _snapshot_metric(snapshots, "cliques_link", "Cliques no link", "cliques_link", "Ajustar CTA e link da bio.", window),
            count_metric("visitas_campanha", "Visitas à landing", _distinct(group_period, "visit_id"), "Comparar promessa do post com a landing.", window=_window(filters), updated_at=updated),
            count_metric("leads_campanha", "Leads", _distinct(group_period, "lead_id"), "Avaliar qualidade do tráfego.", window=_window(filters), updated_at=updated),
            count_metric(
                "qualificados_campanha", "Qualificados",
                _distinct([event for event in group_events if event.get("tipo") == "lead_qualified"], "lead_id"),
                "Avaliar qualidade do tráfego.", window=_window(filters, "lead_created → lead_qualified"), updated_at=updated,
            ),
            count_metric(
                "vendas_campanha", "Vendas",
                _distinct([event for event in group_events if event.get("tipo") == "deal_won"], "lead_id"),
                "Avaliar receita por publicação.", window=_window(filters, "lead_created → deal_won"), updated_at=updated,
            ),
        ]
        visit_num, visit_den = _cohort(
            [event for event in group_period if event.get("tipo") == "landing_view"],
            [event for event in group_events if event.get("tipo") == "lead_created"],
            "visit_id", filters.conversion_window_days,
        )
        metrics.append(
            rate_metric("landing_lead_campanha", "Landing → lead", visit_num, visit_den, "Testar headline e CTA por variante.", window=_window(filters, "landing_view → lead_created"), min_denominator=filters.min_denominator, updated_at=updated)
        )
        latest_clicks = 0
        if snapshots:
            latest = max(snapshots, key=lambda item: _parse_datetime(item.get("coletado_em")) or datetime.min.replace(tzinfo=timezone.utc))
            latest_clicks = int(latest.get("cliques_link") or 0)
        clicks_num = len({
            str(event["lead_id"]) for event in group_events
            if event.get("tipo") == "lead_created" and event.get("lead_id")
        })
        clicks_den = latest_clicks
        metrics.append(
            rate_metric(
                "clique_lead", "Clique → lead (referência)", clicks_num, clicks_den,
                "Comparar criativos.", window=window, min_denominator=filters.min_denominator,
                updated_at=updated,
                note="Indicador de referência, não causal: sem pixel e sem cruzamento de identidade.",
            )
        )
        published = _business_date(post_row.get("publicado_em"), filters.business_tz)
        mapped = bool(post_row) and bool(post_row.get("shortcode")) and bool(post_row.get("campaign_id"))
        metrics.append(
            rate_metric(
                "cobertura_mapeamento", "Cobertura de mapeamento", 1 if mapped else 0, 1 if published else 0,
                "Corrigir mapeamento de post e campanha.", window=_window(filters, "posts publicados no período"),
                min_denominator=1, updated_at=updated,
            )
        )
        rows.append({
            "dimensoes": {"campanha": campaign_slug, "post": shortcode, "utm_content": utm_content or "—"},
            "metricas": metrics,
        })
    return rows


def _build_landings(dataset: DashboardDataset, filters: DashboardFilters, updated: str | None) -> list[dict[str, Any]]:
    lookups = _build_lookups(dataset)
    period = _period_events(dataset.events)
    groups: dict[tuple[str, str], tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
    for event in period:
        slug = _event_slug(event, lookups, "landing_page_slug") or "sem-landing"
        landing = lookups["landings"].get(str(event.get("landing_page_id")), {})
        variant = str(landing.get("variante") or "—")
        groups.setdefault((slug, variant), ([], []))[0].append(event)
    for event in dataset.events:
        slug = _event_slug(event, lookups, "landing_page_slug") or "sem-landing"
        landing = lookups["landings"].get(str(event.get("landing_page_id")), {})
        variant = str(landing.get("variante") or "—")
        if (slug, variant) in groups:
            groups[(slug, variant)][1].append(event)
    if not groups:
        for landing in dataset.landing_pages:
            groups.setdefault((str(landing.get("slug")), str(landing.get("variante") or "—")), ([], []))
    rows = []
    for (slug, variant), (events, all_events) in sorted(groups.items()):
        window = _window(filters)
        cohort_window = _window(filters, "visita → lead")
        form_num, form_den = _cohort(
            [event for event in events if event.get("tipo") == "form_start"],
            [event for event in all_events if event.get("tipo") == "lead_created"],
            "visit_id", filters.conversion_window_days,
        )
        conversion_num, conversion_den = _cohort(
            [event for event in events if event.get("tipo") == "landing_view"],
            [event for event in all_events if event.get("tipo") == "lead_created"],
            "visit_id", filters.conversion_window_days,
        )
        metrics = [
            count_metric("visitas_landing", "Visitas", _distinct(events, "visit_id"), "Comparar variantes.", window=window, updated_at=updated),
            count_metric("form_start", "Início de formulário", _distinct([event for event in events if event.get("tipo") == "form_start"], "visit_id"), "Medir interesse.", window=window, updated_at=updated),
            count_metric("envio_formulario", "Envio de formulário", _distinct([event for event in events if event.get("tipo") == "lead_created"], "lead_id"), "Medir conversão.", window=window, updated_at=updated),
            rate_metric("abandono", "Abandono", form_den - form_num, form_den, "Simplificar campos e consentimento.", window=cohort_window, min_denominator=filters.min_denominator, updated_at=updated),
            rate_metric("conversao_landing", "Conversão landing → lead", conversion_num, conversion_den, "Decidir teste A/B de headline e CTA.", window=cohort_window, min_denominator=filters.min_denominator, updated_at=updated),
        ]
        rows.append({"dimensoes": {"landing": slug, "variante": variant}, "metricas": metrics})
    return rows


def _score_band(value: Any) -> str:
    if value is None:
        return "sem-score"
    try:
        score = int(value)
    except (TypeError, ValueError):
        return "sem-score"
    if score < 40:
        return "0-39"
    if score < 70:
        return "40-69"
    return "70-100"


def _group_leads(lead: dict[str, Any]) -> dict[str, str]:
    return {
        "segmento": _text(lead.get("segmento")),
        "tipo_servico": _text(lead.get("service_type_slug")),
        "porte_equipe": _text(lead.get("porte_equipe")),
        "faixa_score": _score_band(lead.get("score")),
        "etapa": _text(lead.get("status") or lead.get("etapa")),
        "responsavel": _text(lead.get("responsavel_nome") or lead.get("responsavel_id")),
    }


def _stage_time_metric(
    opportunity_ids: set[str],
    history: list[dict[str, Any]],
    filters: DashboardFilters,
    updated: str | None,
) -> dict[str, Any]:
    durations: list[float] = []
    for opportunity_id in opportunity_ids:
        entries = sorted(
            [row for row in history if str(row.get("opportunity_id")) == opportunity_id],
            key=lambda item: _parse_datetime(item.get("alterado_em")) or datetime.min.replace(tzinfo=timezone.utc),
        )
        for previous, current in zip(entries, entries[1:]):
            start = _parse_datetime(previous.get("alterado_em"))
            end = _parse_datetime(current.get("alterado_em"))
            if start and end and end >= start:
                durations.append((end - start).total_seconds() / 3600)
    total = sum(durations)
    return _metric(
        "tempo_em_etapa", "Tempo em cada etapa", f"{total:.1f} h" if durations else "—",
        "Detectar gargalo comercial.", numerator=round(total, 1), denominator=len(durations),
        window=_window(filters, "opportunity_stage_history"), status="ok" if durations else "sem_denominador",
        updated_at=updated,
    )


def _build_leads(
    dataset: DashboardDataset,
    filters: DashboardFilters,
    updated: str | None,
    principal: Any,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for lead in dataset.leads:
        dimensions = _group_leads(lead)
        grouped.setdefault(tuple(dimensions.values()), []).append(lead)
    opportunity_by_lead = {str(row.get("lead_id")): str(row.get("id")) for row in dataset.opportunities}
    rows = []
    for values, leads in sorted(grouped.items()):
        lead_ids = {str(lead["id"]) for lead in leads}
        lead_events = [event for event in dataset.events if str(event.get("lead_id")) in lead_ids]
        metrics = [
            count_metric("volume_leads", "Volume de leads", len(leads), "Ajustar mensagem e qualificação.", window=_window(filters), updated_at=updated)
        ]
        for entry_type, conversion_type, label, _ in CONVERSION_STEPS:
            numerator, denominator = _cohort(
                [event for event in lead_events if event.get("tipo") == entry_type],
                [event for event in lead_events if event.get("tipo") == conversion_type],
                "lead_id", filters.conversion_window_days,
            )
            metrics.append(
                rate_metric(
                    f"etapa_{entry_type}_{conversion_type}", label, numerator, denominator,
                    "Ajustar regra de score e follow-up.",
                    window=_window(filters, f"{entry_type} → {conversion_type}"),
                    min_denominator=filters.min_denominator, updated_at=updated,
                )
            )
        converted = _distinct([event for event in lead_events if event.get("tipo") == "deal_won"], "lead_id")
        metrics.append(
            rate_metric(
                "taxa_responsavel", "Taxa por responsável", converted, len(lead_ids),
                "Rebalancear carteira.", window=_window(filters, "leads atribuídos no período"),
                min_denominator=filters.min_denominator, updated_at=updated,
            )
        )
        qualified = _distinct([event for event in lead_events if event.get("tipo") == "lead_qualified"], "lead_id")
        metrics.append(
            rate_metric(
                "qualidade_score", "Qualidade por score", qualified, len(lead_ids),
                "Recalibrar score.", window=_window(filters, "coorte de lead"),
                min_denominator=filters.min_denominator, updated_at=updated,
            )
        )
        opportunity_ids = {opportunity_by_lead[lead_id] for lead_id in lead_ids if lead_id in opportunity_by_lead}
        metrics.append(_stage_time_metric(opportunity_ids, dataset.stage_history, filters, updated))
        rows.append({"dimensoes": dict(zip(_group_leads(leads[0]).keys(), values)), "metricas": metrics})
    if getattr(principal, "role", None) in {"admin", "comercial"}:
        for lead in sorted(dataset.leads, key=lambda item: _parse_datetime(item.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc)):
            rows.append({
                "tipo_linha": "individual",
                "dimensoes": {
                    **_group_leads(lead),
                    "lead_id": str(lead.get("id")),
                    "nome": _text(lead.get("nome")),
                    "contato": _text(lead.get("email") or lead.get("phone_e164")),
                },
                "metricas": [],
            })
    return rows


def _event_service(event: dict[str, Any], lookups: dict[str, Any]) -> str:
    value = event.get("tipo_servico")
    if value:
        return str(value)
    lead = lookups["leads"].get(str(event.get("lead_id")), {})
    return str(lead.get("service_type_slug") or "sem-servico")


def _maintenance_settings(dataset: DashboardDataset, service_slug: str) -> tuple[Any, Any]:
    for config in dataset.maintenance_configs:
        if config.get("service_type_slug") == service_slug:
            return config.get("intervalo_dias"), config.get("antecedencia_dias")
    return None, None


def _average_lead_time(events: list[dict[str, Any]], filters: DashboardFilters, updated: str | None) -> dict[str, Any]:
    values: list[int] = []
    for event in events:
        properties = event.get("propriedades") or {}
        if isinstance(properties, str):
            try:
                properties = json.loads(properties)
            except ValueError:
                properties = {}
        proxima = properties.get("proxima_data")
        alvo = properties.get("data_alvo")
        if proxima and alvo:
            values.append((date.fromisoformat(str(proxima)) - date.fromisoformat(str(alvo))).days)
    average = sum(values) / len(values) if values else None
    return _metric(
        "antecedencia_media", "Antecedência média", f"{average:.1f} dias" if average is not None else "—",
        "Validar R aplicado.", numerator=round(average, 1) if average is not None else None,
        denominator=len(values), window=_window(filters, "reminder_scheduled"),
        status="ok" if average is not None else "sem_denominador", updated_at=updated,
    )


def _build_reminders(dataset: DashboardDataset, filters: DashboardFilters, updated: str | None) -> list[dict[str, Any]]:
    lookups = _build_lookups(dataset)
    product_events = [event for event in dataset.events if event.get("tipo") in PRODUCT_EVENT_TYPES]
    rows = []
    for service in sorted(dataset.service_types, key=lambda item: str(item.get("slug"))):
        slug = str(service.get("slug"))
        interval, lead_days = _maintenance_settings(dataset, slug)
        configured_rules = sum(1 for rule in dataset.maintenance_rules if rule.get("service_type_slug") == slug)
        dimensions = {
            "tipo_servico": slug,
            "X_dias": _text(interval),
            "R_dias": _text(lead_days),
        }
        if not product_events:
            rows.append({
                "dimensoes": dimensions,
                "metricas": [
                    _metric(
                        "telemetria", "Telemetria de produto", "sem telemetria",
                        "Instrumentar eventos de manutenção antes de otimizar o serviço.",
                        window=_window(filters), status="sem_telemetria", updated_at=updated,
                        note="Nenhum evento de produto no período; zeros não são exibidos.",
                    ),
                    count_metric(
                        "regras_configuradas", "Regras configuradas", configured_rules,
                        "Conferir adoção por tipo de serviço.", window=_window(filters),
                        updated_at=updated, status="ok" if configured_rules else "sem_configuracao",
                        note="X e R permanecem configuráveis; nenhum valor fixo é assumido.",
                    ),
                ],
            })
            continue
        service_events = [event for event in product_events if _event_service(event, lookups) == slug]
        period_events = _period_events(service_events)
        by_type = lambda event_type: [event for event in service_events if event.get("tipo") == event_type]
        scheduled_num = _distinct(by_type("reminder_scheduled"), "lead_id")
        sent_num = _distinct(by_type("reminder_sent"), "lead_id")
        confirmed_num = _distinct(by_type("maintenance_confirmed"), "lead_id")
        rescheduled_num = _distinct(by_type("maintenance_rescheduled"), "lead_id")
        metrics = [
            count_metric("regras_criadas", "Regras criadas", _distinct(by_type("maintenance_rule_created"), "lead_id"), "Ajustar adoção por serviço.", window=_window(filters), updated_at=updated),
            count_metric("lembretes_agendados", "Lembretes agendados", scheduled_num, "Conferir cálculo de data_alvo.", window=_window(filters), updated_at=updated),
            rate_metric("taxa_envio", "Taxa de envio", sent_num, scheduled_num, "Ajustar canal e roteiro.", window=_window(filters, "reminder_scheduled → reminder_sent"), min_denominator=filters.min_denominator, updated_at=updated),
            _average_lead_time(by_type("reminder_scheduled"), filters, updated),
            count_metric("confirmacoes", "Confirmações", confirmed_num, "Medir retorno efetivo.", window=_window(filters), updated_at=updated),
            rate_metric("taxa_reagendamento", "Taxa de reagendamento", rescheduled_num, confirmed_num, "Ajustar X, canal e texto.", window=_window(filters, "confirmação → reagendamento"), min_denominator=filters.min_denominator, updated_at=updated),
        ]
        rows.append({"dimensoes": dimensions, "metricas": metrics, "telemetria": len(period_events)})
    return rows


def build_report(
    view: str,
    dataset: DashboardDataset,
    filters: DashboardFilters,
    principal: Any,
) -> dict[str, Any]:
    if view not in VIEWS:
        raise ApiError(404, "UNKNOWN_VIEW", "Visão desconhecida.")
    role = getattr(principal, "role", None)
    if role not in VIEW_ROLES[view]:
        raise ApiError(403, "FORBIDDEN_VIEW", "Papel sem acesso a esta visão.")
    filtered = filter_dataset(dataset, filters)
    updated = _last_update(filtered.events)
    builders: dict[str, Callable[[], list[dict[str, Any]]]] = {
        "visao-geral": lambda: _build_overview(filtered, filters, updated),
        "publicacoes-campanhas": lambda: _build_publications(filtered, filters, updated),
        "landing-pages": lambda: _build_landings(filtered, filters, updated),
        "leads-vendas": lambda: _build_leads(filtered, filters, updated, principal),
        "lembretes-manutencao": lambda: _build_reminders(filtered, filters, updated),
    }
    return {
        "visao": view,
        "titulo": VIEWS[view],
        "papel": role,
        "filtros": filters.as_dict(),
        "window_start": filters.start.isoformat(),
        "window_end": filters.end.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "conversion_window_days": filters.conversion_window_days,
        "min_denominator": filters.min_denominator,
        "ultima_atualizacao": updated,
        "rows": builders[view](),
    }


def _safe_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def render_csv(report: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([
        "visao", "window_start", "window_end", "generated_at", "filtros", "dimensoes",
        "metrica", "rotulo", "valor", "numerador", "denominador", "janela", "status",
        "ultima_atualizacao", "origem", "coletado_em", "acao", "observacao",
    ])
    common = [
        report["visao"], report["window_start"], report["window_end"], report["generated_at"],
        json.dumps(report["filtros"], ensure_ascii=False, sort_keys=True),
    ]
    for row in report["rows"]:
        dimensions = json.dumps(row.get("dimensoes", {}), ensure_ascii=False, sort_keys=True)
        metrics = row.get("metricas") or [{}]
        for metric in metrics:
            writer.writerow([_safe_cell(value) for value in [
                *common,
                dimensions,
                metric.get("codigo", "lead_individual"),
                metric.get("rotulo", "Lead individual"),
                metric.get("valor", _text(row.get("dimensoes", {}).get("nome"))),
                metric.get("numerador"),
                metric.get("denominador"),
                metric.get("janela"),
                metric.get("status", "individual"),
                metric.get("ultima_atualizacao", report.get("ultima_atualizacao")),
                metric.get("origem"),
                metric.get("coletado_em"),
                metric.get("acao"),
                metric.get("observacao"),
            ]])
    return output.getvalue()
