from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field_errors: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field_errors = field_errors or {}


def validation_error(field_errors: dict[str, str], message: str = "Revise os campos destacados.") -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", message, field_errors)
