from __future__ import annotations

import json
import uuid
from typing import Awaitable, Callable

from app.settings import Settings

Scope = dict[str, object]
Message = dict[str, object]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        b"connect-src 'self'; font-src 'self'; form-action 'self'; base-uri 'none'; "
        b"object-src 'none'; frame-ancestors 'none'",
    ),
]


class StreamingPayloadLimit:
    def __init__(self, app: App, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith("/v1/"):
            await self.app(scope, receive, send)
            return

        limit = int(self.settings.setting("MAX_PAYLOAD_BYTES"))
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            body = message.get("body") or b""
            if not isinstance(body, bytes):
                body = bytes(body)
            total += len(body)
            if total > limit:
                await self._too_large(send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        buffered = b"".join(chunks)
        consumed = False

        async def replay() -> Message:
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _too_large(self, send: Send) -> None:
        request_id = str(uuid.uuid4())
        body = json.dumps(
            {
                "code": "PAYLOAD_TOO_LARGE",
                "message": "Payload acima do limite permitido.",
                "request_id": request_id,
            }
        ).encode("utf-8")
        headers = [(b"content-type", b"application/json"), (b"x-request-id", request_id.encode())]
        headers.extend(SECURITY_HEADERS)
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": body})
