from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_landing_has_no_external_resources():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assets = html + css + javascript
    assert "http://" not in assets
    assert "https://" not in assets
    assert "gtag" not in assets
    assert "facebook" not in assets
    assert "pixel" not in assets


def test_landing_reads_only_configured_url_parameters():
    javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert "config.allowed_params" in javascript
    assert "new URLSearchParams" in javascript
    assert "params.get(name)" in javascript
    assert "localStorage" not in javascript
    assert "document.cookie" not in javascript


def test_consent_is_unchecked_by_default():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    checkbox = next(line for line in html.splitlines() if 'id="consentimento"' in line)
    assert 'type="checkbox"' in checkbox
    assert "checked" not in checkbox
