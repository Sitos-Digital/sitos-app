from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from app.settings import Settings

COOKIE_NAME = "sitos_dashboard_session"


def _encode_part(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode_part(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _signature(payload: str, settings: Settings) -> str:
    digest = hmac.new(
        settings.dashboard_session_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return _encode_part(digest)


def mint_session(subject: str, settings: Settings, now: int | None = None) -> str:
    issued_at = int(now if now is not None else time.time())
    payload = _encode_part(
        json.dumps(
            {"sub": subject, "iat": issued_at, "exp": issued_at + settings.dashboard_session_ttl_seconds},
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    )
    return f"{payload}.{_signature(payload, settings)}"


def read_session(token: str | None, settings: Settings, now: int | None = None) -> str | None:
    if not token or "." not in token:
        return None
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(signature, _signature(payload, settings)):
        return None
    try:
        claims: dict[str, Any] = json.loads(_decode_part(payload))
    except (ValueError, TypeError):
        return None
    subject = claims.get("sub")
    expires = claims.get("exp")
    if not isinstance(subject, str) or not subject or not isinstance(expires, int):
        return None
    if expires <= int(now if now is not None else time.time()):
        return None
    return subject


def cookie_options(settings: Settings) -> dict[str, Any]:
    return {
        "key": COOKIE_NAME,
        "httponly": True,
        "secure": settings.is_production,
        "samesite": "strict",
        "path": "/",
        "max_age": settings.dashboard_session_ttl_seconds,
    }
