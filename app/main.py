from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict, deque
from datetime import date
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from app.auth import decode_oidc_claims, resolve_principal
from app.capture import CaptureOutcome, capture_lead, validate_idempotency_key
from app.dashboard import VIEWS, DashboardFilters, build_report, parse_filters, render_csv
from app.dashboard_repository import DashboardRepository
from app.errors import ApiError
from app.events import EventOutcome, record_event
from app.repository import PostgresRepository
from app.schemas import (
    CaptureIn,
    DashboardEventIn,
    EventIn,
    InstagramMetricIn,
    PrivacyCorrectionIn,
    PrivacyEliminationIn,
    PrivacyRequestIn,
    PrivacyRevocationIn,
)
from app.middleware import StreamingPayloadLimit
from app.privacy import (
    correct_lead,
    eliminate_lead,
    export_lead,
    list_audit,
    list_requests,
    register_request,
    revoke_consent,
)
from app.sentry_monitoring import init_monitoring
from app.session import COOKIE_NAME, cookie_options, mint_session, read_session
from app.settings import Settings

logger = logging.getLogger(__name__)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; form-action 'self'; base-uri 'none'; "
    "object-src 'none'; frame-ancestors 'none'"
)


@lru_cache(maxsize=1)
def cached_settings() -> Settings:
    init_monitoring()
    settings = Settings.from_env()
    logger.info(
        "dashboard_auth_configured",
        extra={"environment": settings.environment, "auth_mode": settings.dashboard_auth_mode},
    )
    return settings


async def get_settings() -> Settings:
    return cached_settings()


async def get_repository(settings: Settings = Depends(get_settings)) -> PostgresRepository:
    return PostgresRepository(settings.database_url)


async def get_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    repository: PostgresRepository = Depends(get_repository),
) -> Any:
    session_token = request.cookies.get(COOKIE_NAME) if not authorization else None
    session_subject = read_session(session_token, settings) if session_token else None
    if session_subject and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get("X-CSRF-Protection") != "1":
            raise ApiError(403, "CSRF_REQUIRED", "Cabeçalho X-CSRF-Protection obrigatório.")
    return await resolve_principal(
        request, authorization, settings, repository, session_subject=session_subject
    )


async def get_dashboard_repository(
    repository: PostgresRepository = Depends(get_repository),
) -> DashboardRepository:
    return DashboardRepository(repository)


async def dashboard_filters(
    from_: date = Query(..., alias="from"),
    to: date = Query(...),
    campaign_slug: str | None = None,
    post_shortcode: str | None = None,
    landing_page_slug: str | None = None,
    utm_content: str | None = None,
    segmento: str | None = None,
    service_type_slug: str | None = None,
    origem: str | None = None,
    responsavel_id: str | None = None,
    etapa: str | None = None,
    settings: Settings = Depends(get_settings),
) -> DashboardFilters:
    return parse_filters(
        from_,
        to,
        campaign_slug=campaign_slug,
        post_shortcode=post_shortcode,
        landing_page_slug=landing_page_slug,
        utm_content=utm_content,
        segmento=segmento,
        service_type_slug=service_type_slug,
        origem=origem,
        responsavel_id=responsavel_id,
        etapa=etapa,
        conversion_window_days=int(settings.setting("FUNNEL_CONVERSION_WINDOW_DAYS")),
        min_denominator=int(settings.setting("MIN_DENOMINATOR")),
        business_tz=str(settings.setting("BUSINESS_TZ")),
    )


_ratelock = Lock()
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


async def enforce_rate_limit(request: Request, settings: Settings = Depends(get_settings)) -> None:
    if not settings.rate_limit_enabled:
        return
    key = (request.client.host if request.client else "unknown", request.url.path)
    limit = int(settings.setting("RATE_LIMIT_PER_MINUTE"))
    now = time.monotonic()
    with _ratelock:
        window = _hits[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= limit:
            raise ApiError(429, "RATE_LIMITED", "Muitas requisicoes. Tente novamente em instantes.")
        window.append(now)


app = FastAPI(
    title="Sitos — API do funil e dashboard",
    version="1.0.0",
    description=(
        "Captura server-side sem pixel. Parametros de URL permitidos: utm_source, utm_medium, "
        "utm_campaign e utm_content; utm_medium aceita somente organic. Toda escrita exige o header "
        "Idempotency-Key. A politica de expiracao e CAPTURE_KEY_TTL_HOURS configurado em app_setting "
        "e o fingerprint e SHA-256 do JSON canonico dos campos semanticos normalizados, excluindo "
        "occurred_at e a propria chave. O dashboard usa /v1/dashboard/{visao} e "
        "/v1/dashboard/{visao}/export com autenticacao OIDC. Rotas /v1/privacy/* exigem o papel "
        "privacidade e implementam direitos do titular; a sessao BFF usa cookie HttpOnly."
    ),
)


app.add_middleware(StreamingPayloadLimit, settings=cached_settings())


def build_error_body(
    request_id: str | None,
    code: str,
    message: str,
    field_errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if field_errors:
        body["field_errors"] = field_errors
    return body


def error_body(request: Request, code: str, message: str, field_errors: dict[str, str] | None = None) -> tuple[str, dict[str, Any]]:
    request_id = getattr(request.state, "request_id", None) or request.headers.get("X-Request-Id") or str(uuid.uuid4())
    return request_id, build_error_body(request_id, code, message, field_errors)


async def request_context(request: Request) -> str:
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    return request_id


def security_headers(request_id: str) -> dict[str, str]:
    return {
        "X-Request-Id": request_id,
        "Content-Security-Policy": CSP,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


async def enforce_payload_size(request: Request, settings: Settings = Depends(get_settings)) -> None:
    content_length = request.headers.get("content-length")
    limit = int(settings.setting("MAX_PAYLOAD_BYTES"))
    if content_length and request.url.path.startswith("/v1/") and int(content_length) > limit:
        raise ApiError(422, "VALIDATION_ERROR", "Payload acima do limite permitido.")


def json_response(request_id: str, status_code: int, content: Any) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=content,
        headers=security_headers(request_id),
    )


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    request_id, body = error_body(request, exc.code, exc.message, exc.field_errors)
    return JSONResponse(
        status_code=exc.status_code,
        content=body,
        headers=security_headers(request_id),
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    if any(item["type"] == "json_invalid" for item in errors):
        request_id, body = error_body(request, "MALFORMED_JSON", "JSON malformado.")
        return JSONResponse(status_code=400, content=body, headers=security_headers(request_id))
    field_errors = {}
    for item in errors:
        location = [str(part) for part in item["loc"] if str(part) not in {"body", "query", "header"}]
        key = ".".join(location) or "body"
        field_errors.setdefault(key, item["msg"])
    request_id, body = error_body(
        request, "VALIDATION_ERROR", "Revise os campos destacados.", field_errors
    )
    return JSONResponse(status_code=422, content=body, headers=security_headers(request_id))


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/auth/session")
async def create_session(
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    repository: PostgresRepository = Depends(get_repository),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    if settings.dashboard_auth_mode == "dev":
        raise ApiError(404, "NOT_FOUND", "Sessão BFF indisponível no modo de desenvolvimento.")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "UNAUTHENTICATED", "Informe o token OIDC no cabeçalho Authorization.")
    decode_oidc_claims(authorization.split(" ", 1)[1].strip(), settings)
    principal = await resolve_principal(request, authorization, settings, repository)
    response = json_response(request_id, 201, {
        "code": "DASHBOARD_SESSION_CREATED",
        "papel": principal.role,
        "expires_in": settings.dashboard_session_ttl_seconds,
    })
    response.set_cookie(
        value=mint_session(principal.subject, settings),
        **cookie_options(settings),
    )
    return response


@app.delete("/v1/auth/session")
async def delete_session(
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    response = json_response(request_id, 200, {"code": "DASHBOARD_SESSION_CLEARED"})
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        secure=settings.is_production,
        httponly=True,
        samesite="strict",
    )
    return response


@app.get("/v1/public/config")
async def public_config(repository: PostgresRepository = Depends(get_repository)) -> dict[str, Any]:
    try:
        with repository.read() as tx:
            config = tx.get_public_config()
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno. Nao foi possivel concluir.") from exc
    if not config["consent"] or not config["benefit"]:
        raise ApiError(503, "CONFIGURATION_INCOMPLETE", "Configuracao inicial ainda nao semeada.")
    settings_values = config["settings"]
    landing = config["landing_pages"][0] if config["landing_pages"] else None
    if not landing:
        raise ApiError(503, "CONFIGURATION_INCOMPLETE", "Nenhuma landing page ativa.")
    content = settings_values.get("LANDING_CONTENT", {}).get(landing["slug"], {})
    intervals = settings_values.get("MAINTENANCE_INTERVAL_DAYS", {})
    reminders = settings_values.get("REMINDER_LEAD_DAYS", {})
    return {
        "allowed_params": settings_values.get("ALLOWED_UTM_PARAMS", []),
        "allowed_mediums": settings_values.get("ALLOWED_UTM_MEDIUM", []),
        "segments": settings_values.get("ACTIVE_SEGMENTS", []),
        "landing_page": {**landing, **content},
        "service_types": [
            {
                **item,
                "x_days": intervals.get(item["slug"]),
                "r_days": reminders.get(item["slug"]),
            }
            for item in config["service_types"]
        ],
        "team_size_ranges": settings_values.get("TEAM_SIZE_RANGES", []),
        "consent": config["consent"],
        "benefit": config["benefit"],
    }


@app.post("/v1/events")
async def create_event(
    payload: EventIn,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    try:
        outcome: EventOutcome = record_event(
            payload, validate_idempotency_key(idempotency_key), settings, repository
        )
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno. Nao foi possivel concluir.") from exc
    return json_response(request_id, outcome.status_code, outcome.response)


@app.post("/v1/captures")
async def create_capture(
    payload: CaptureIn,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    try:
        outcome: CaptureOutcome = capture_lead(payload, idempotency_key, settings, repository)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno. Nao foi possivel concluir.") from exc
    return json_response(request_id, outcome.status_code, outcome.response)


@app.get("/v1/dashboard/{visao}")
async def dashboard_view(
    visao: str,
    request: Request,
    filters: DashboardFilters = Depends(dashboard_filters),
    principal: Any = Depends(get_principal),
    dashboard_repository: DashboardRepository = Depends(get_dashboard_repository),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    if visao not in VIEWS:
        raise ApiError(404, "UNKNOWN_VIEW", "Visão desconhecida.")
    try:
        dataset = dashboard_repository.load(visao, filters, principal)
        report = build_report(visao, dataset, filters, principal)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao gerar o dashboard.") from exc
    return json_response(request_id, 200, report)


@app.get("/v1/dashboard/{visao}/export")
async def dashboard_export(
    visao: str,
    filters: DashboardFilters = Depends(dashboard_filters),
    principal: Any = Depends(get_principal),
    dashboard_repository: DashboardRepository = Depends(get_dashboard_repository),
    request_id: str = Depends(request_context),
) -> Response:
    if visao not in VIEWS:
        raise ApiError(404, "UNKNOWN_VIEW", "Visão desconhecida.")
    try:
        dataset = dashboard_repository.load(visao, filters, principal)
        report = build_report(visao, dataset, filters, principal)
        content = render_csv(report)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao exportar o dashboard.") from exc
    headers = security_headers(request_id)
    headers["Content-Disposition"] = f'attachment; filename="dashboard-{visao}.csv"'
    return Response(content=content.encode("utf-8"), media_type="text/csv; charset=utf-8", headers=headers)


@app.post("/v1/instagram-metrics")
async def import_instagram_metric(
    payload: InstagramMetricIn,
    principal: Any = Depends(get_principal),
    dashboard_repository: DashboardRepository = Depends(get_dashboard_repository),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    if principal.role not in {"admin", "conteudo"}:
        raise ApiError(403, "FORBIDDEN", "Papel sem permissão para importar Insights.")
    metric_id, created = dashboard_repository.upsert_metric(payload, principal)
    return json_response(request_id, 201 if created else 200, {
        "code": "METRIC_SNAPSHOT_CREATED" if created else "METRIC_SNAPSHOT_UPDATED",
        "metric_id": str(metric_id),
        "origem": payload.origem,
        "coletado_em": payload.coletado_em.isoformat(),
    })


@app.post("/v1/dashboard/events")
async def create_dashboard_event(
    payload: DashboardEventIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Any = Depends(get_principal),
    dashboard_repository: DashboardRepository = Depends(get_dashboard_repository),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    if payload.tipo.startswith(("maintenance_", "reminder_")):
        allowed = {"admin", "produto"}
    else:
        allowed = {"admin", "comercial"}
    if principal.role not in allowed:
        raise ApiError(403, "FORBIDDEN", "Papel sem permissão para este evento.")
    event_id, created = dashboard_repository.insert_event(
        payload, validate_idempotency_key(idempotency_key), principal
    )
    return json_response(request_id, 201 if created else 200, {
        "code": "DASHBOARD_EVENT_CREATED" if created else "DASHBOARD_EVENT_DUPLICATE",
        "evento_id": str(event_id),
        "tipo": payload.tipo,
    })


@app.post("/v1/privacy/requests")
async def create_privacy_request(
    payload: PrivacyRequestIn,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    try:
        pedido_id = register_request(repository, payload, principal, settings)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao registrar pedido de privacidade.") from exc
    return json_response(request_id, 201, {
        "code": "PRIVACY_REQUEST_REGISTRADA", "pedido_id": str(pedido_id)
    })


@app.get("/v1/privacy/requests")
async def get_privacy_requests(
    lead_id: UUID | None = None,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    try:
        content = list_requests(repository, principal, lead_id)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao consultar pedidos.") from exc
    return json_response(request_id, 200, content)


@app.get("/v1/privacy/audit")
async def get_privacy_audit(
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    try:
        content = list_audit(repository, principal)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao consultar auditoria.") from exc
    return json_response(request_id, 200, content)


@app.post("/v1/privacy/leads/{lead_id}/consents/revocation")
async def revoke_lead_consent(
    lead_id: UUID,
    payload: PrivacyRevocationIn,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    try:
        content = revoke_consent(repository, lead_id, payload, principal, settings)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao revogar consentimento.") from exc
    return json_response(request_id, 200, {"code": "CONSENTIMENTO_REVOGADO", **content})


@app.patch("/v1/privacy/leads/{lead_id}")
async def correct_lead_data(
    lead_id: UUID,
    payload: PrivacyCorrectionIn,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    try:
        content = correct_lead(repository, lead_id, payload, principal, settings)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao corrigir lead.") from exc
    return json_response(request_id, 200, {"code": "LEAD_CORRIGIDO", **content})


@app.get("/v1/privacy/leads/{lead_id}/portability")
async def export_lead_data(
    lead_id: UUID,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
) -> JSONResponse:
    try:
        content = export_lead(repository, lead_id, principal, settings)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao portar dados.") from exc
    return json_response(request_id, 200, {"code": "LEAD_PORTADO", "dados": content})


@app.delete("/v1/privacy/leads/{lead_id}")
async def delete_lead_data(
    lead_id: UUID,
    payload: PrivacyEliminationIn | None = None,
    principal: Any = Depends(get_principal),
    repository: PostgresRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    request_id: str = Depends(request_context),
    _rate: None = Depends(enforce_rate_limit),
    _size: None = Depends(enforce_payload_size),
) -> JSONResponse:
    elimination = payload or PrivacyEliminationIn()
    try:
        content = eliminate_lead(repository, lead_id, elimination, principal, settings)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(500, "INTERNAL_ERROR", "Erro interno ao eliminar lead.") from exc
    return json_response(request_id, 200, content)


WEB_ROOT: Path = cached_settings().web_root
def static_file(filename: str, root: Path, request_id: str) -> FileResponse:
    candidate = (root / filename).resolve()
    if not candidate.is_relative_to(root.resolve()) or not candidate.is_file():
        raise ApiError(404, "NOT_FOUND", "Arquivo nao encontrado.")
    return FileResponse(candidate, headers=security_headers(request_id))


@app.get("/static/{filename:path}", include_in_schema=False)
async def static_asset(filename: str, request_id: str = Depends(request_context)) -> FileResponse:
    return static_file(filename, WEB_ROOT, request_id)


@app.get("/beneficios/{filename:path}", include_in_schema=False)
async def benefit_asset(filename: str, request_id: str = Depends(request_context)) -> FileResponse:
    return static_file(filename, WEB_ROOT / "beneficios", request_id)


@app.get("/", include_in_schema=False)
async def index(request_id: str = Depends(request_context)) -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html", headers=security_headers(request_id))


@app.get("/privacidade", include_in_schema=False)
async def privacy(request_id: str = Depends(request_context)) -> FileResponse:
    return FileResponse(WEB_ROOT / "privacidade.html", headers=security_headers(request_id))


@app.get("/dashboard", include_in_schema=False)
async def dashboard_page(request_id: str = Depends(request_context)) -> FileResponse:
    return static_file("dashboard.html", WEB_ROOT, request_id)
