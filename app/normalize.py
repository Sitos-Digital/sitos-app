from __future__ import annotations

import re
import unicodedata

import phonenumbers
from email_validator import EmailNotValidError, validate_email

CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
WHITESPACE = re.compile(r"\s+")


def normalize_text(value: str) -> str:
    without_controls = CONTROL_CHARS.sub(" ", value)
    folded = unicodedata.normalize("NFC", without_controls)
    return WHITESPACE.sub(" ", folded).strip()


def normalize_email(value: str) -> tuple[str, str]:
    candidate = re.sub(r"\s+", "", normalize_text(value))
    try:
        validated = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError("E-mail invalido.") from exc
    local, domain = candidate.rsplit("@", 1)
    return f"{local}@{domain.lower()}", validated.normalized.lower()


def normalize_phone(value: str, region: str = "BR", country_code: int = 55) -> str:
    candidate = normalize_text(value)
    try:
        parsed = phonenumbers.parse(candidate, region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Telefone invalido para o Brasil.") from exc
    if not phonenumbers.is_valid_number(parsed) or parsed.country_code != country_code:
        raise ValueError("Telefone invalido para o Brasil.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def resolve_contact(
    contato: str | None,
    email: str | None,
    telefone: str | None,
) -> tuple[str, str]:
    supplied = [value for value in (contato, email, telefone) if value is not None]
    if len(supplied) != 1:
        raise ValueError("Informe um unico canal de contato.")
    raw = supplied[0].strip()
    if not raw:
        raise ValueError("Informe e-mail ou telefone.")
    if "@" in raw:
        display, key = normalize_email(raw)
        return display, f"email:{key}"
    phone = normalize_phone(raw)
    return phone, f"phone:{phone}"
