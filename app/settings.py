from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "funnel.json"
DEVELOPMENT_ENVIRONMENTS = {"development", "dev", "local", "test", "testing"}


@dataclass(frozen=True)
class Settings:
    funnel: dict[str, Any]
    config_path: Path
    database_url: str | None
    commercial_webhook_url: str | None
    commercial_webhook_token: str | None
    webhook_timeout_seconds: float
    rate_limit_enabled: bool
    environment: str
    dashboard_auth_mode: str
    oidc_issuer: str | None
    oidc_audience: str | None
    oidc_jwks_url: str | None
    oidc_roles_claim: str
    dashboard_roles_claim_required: bool
    dashboard_dev_subject: str | None
    dashboard_session_secret: str
    dashboard_session_ttl_seconds: int
    privacy_hash_pepper: str

    @classmethod
    def from_env(cls) -> "Settings":
        config_path = Path(os.getenv("FUNNEL_CONFIG", str(DEFAULT_CONFIG))).resolve()
        with config_path.open(encoding="utf-8") as handle:
            funnel = json.load(handle)
        environment = (
            os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "development"
        ).strip().lower()
        auth_mode = os.getenv("DASHBOARD_AUTH_MODE", "oidc").strip().lower()
        is_development = environment in DEVELOPMENT_ENVIRONMENTS

        if auth_mode == "dev" and not is_development:
            raise RuntimeError(
                "DASHBOARD_AUTH_MODE=dev so e permitido em ambiente de desenvolvimento; "
                "configure DASHBOARD_AUTH_MODE=oidc e OIDC_ISSUER/OIDC_AUDIENCE/OIDC_JWKS_URL."
            )
        if auth_mode not in {"dev", "oidc"}:
            raise RuntimeError("DASHBOARD_AUTH_MODE deve ser 'dev' ou 'oidc'.")
        if auth_mode == "oidc" and not is_development:
            missing = [
                name
                for name, value in (
                    ("OIDC_ISSUER", os.getenv("OIDC_ISSUER")),
                    ("OIDC_AUDIENCE", os.getenv("OIDC_AUDIENCE")),
                    ("OIDC_JWKS_URL", os.getenv("OIDC_JWKS_URL")),
                )
                if not value
            ]
            if missing:
                raise RuntimeError(
                    "Ambiente nao de desenvolvimento: variaveis OIDC obrigatorias ausentes: " + ", ".join(missing)
                )

        session_secret = os.getenv("DASHBOARD_SESSION_SECRET") or None
        privacy_pepper = os.getenv("PRIVACY_HASH_PEPPER") or None
        if not is_development and not session_secret:
            raise RuntimeError("DASHBOARD_SESSION_SECRET e obrigatorio fora de desenvolvimento.")
        if not is_development and not privacy_pepper:
            raise RuntimeError("PRIVACY_HASH_PEPPER e obrigatorio fora de desenvolvimento.")

        return cls(
            funnel=funnel,
            config_path=config_path,
            database_url=os.getenv("DATABASE_URL"),
            commercial_webhook_url=os.getenv("COMMERCIAL_WEBHOOK_URL") or None,
            commercial_webhook_token=os.getenv("COMMERCIAL_WEBHOOK_TOKEN") or None,
            webhook_timeout_seconds=float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "5")),
            rate_limit_enabled=os.getenv("RATE_LIMIT_ENABLED", "true").lower() != "false",
            environment=environment,
            dashboard_auth_mode=auth_mode,
            oidc_issuer=os.getenv("OIDC_ISSUER") or None,
            oidc_audience=os.getenv("OIDC_AUDIENCE") or None,
            oidc_jwks_url=os.getenv("OIDC_JWKS_URL") or None,
            oidc_roles_claim=os.getenv("DASHBOARD_ROLES_CLAIM", "realm_access.roles"),
            dashboard_roles_claim_required=os.getenv("DASHBOARD_ROLES_CLAIM_REQUIRED", "true").strip().lower() not in {"0", "false", "no", "off"},
            dashboard_dev_subject=os.getenv("DASHBOARD_DEV_SUBJECT") or None,
            dashboard_session_secret=session_secret or secrets.token_urlsafe(32),
            dashboard_session_ttl_seconds=int(os.getenv("DASHBOARD_SESSION_TTL_SECONDS", "900")),
            privacy_hash_pepper=privacy_pepper or secrets.token_urlsafe(32),
        )

    @property
    def is_production(self) -> bool:
        return self.environment not in DEVELOPMENT_ENVIRONMENTS

    def setting(self, key: str) -> Any:
        return self.funnel["settings"][key]["value"]

    @property
    def web_root(self) -> Path:
        return ROOT / "web"
