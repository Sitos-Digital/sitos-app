from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_maintenance_config_projection_matches_schema():
    migration = (ROOT / "migrations" / "0001_init.sql").read_text(encoding="utf-8")
    block = migration.split("CREATE TABLE maintenance_config (", 1)[1].split(");", 1)[0]
    columns = {
        token
        for line in block.splitlines()
        for token in re.findall(r"^\s*([a-z_][a-z0-9_]*)", line)
    }
    source = (ROOT / "app" / "dashboard_repository.py").read_text(encoding="utf-8")
    referenced = set(re.findall(r"\bmc\.([a-z_][a-z0-9_]*)", source))
    assert referenced
    assert referenced <= columns, referenced - columns
