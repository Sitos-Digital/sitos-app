from __future__ import annotations

import pytest

from app.normalize import normalize_email, normalize_phone, normalize_text, resolve_contact


def test_normalize_text_collapses_whitespace_and_controls():
    assert normalize_text("  Ana\u0009  Souza \n") == "Ana Souza"


def test_normalize_email_preserves_local_part_and_lowers_domain():
    display, key = normalize_email("  Ana.Souza@EXAMPLE.COM ")
    assert display == "Ana.Souza@example.com"
    assert key == "ana.souza@example.com"


def test_normalize_phone_to_e164():
    assert normalize_phone("(11) 99999-9999") == "+5511999999999"
    assert normalize_phone("+55 11 99999 9999") == "+5511999999999"


def test_invalid_phone_is_rejected():
    with pytest.raises(ValueError):
        normalize_phone("123456")


def test_resolve_contact_requires_single_channel():
    display, key = resolve_contact("(11) 99999-9999", None, None)
    assert display == "+5511999999999"
    assert key == "phone:+5511999999999"
    with pytest.raises(ValueError):
        resolve_contact("ana@example.com", "ana@example.com", None)
