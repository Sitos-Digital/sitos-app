from __future__ import annotations

import hashlib
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
LOCK_ID = 731905


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _ensure_table(conn: psycopg.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migration (
          versao text PRIMARY KEY,
          checksum text NOT NULL,
          aplicada_em timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    conn.commit()


def migrate(dsn: str) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        _ensure_table(conn)
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name.endswith(".down.sql"):
                continue
            version = path.stem.split("_", 1)[0]
            sql = path.read_text(encoding="utf-8")
            checksum = _checksum(sql)
            existing = conn.execute(
                "SELECT checksum FROM schema_migration WHERE versao = %s", (version,)
            ).fetchone()
            if existing:
                if existing[0] != checksum:
                    raise RuntimeError(f"Migration {version} was modified after being applied.")
                continue
            conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migration (versao, checksum) VALUES (%s, %s)",
                (version, checksum),
            )
            conn.commit()
            applied.append(version)
    return applied


def rollback_last(dsn: str) -> str | None:
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        _ensure_table(conn)
        row = conn.execute(
            "SELECT versao FROM schema_migration ORDER BY versao DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        version = row[0]
        down_path = next(MIGRATIONS.glob(f"{version}_*.down.sql"), None)
        if not down_path:
            raise RuntimeError(f"No down migration for version {version}.")
        conn.execute(down_path.read_text(encoding="utf-8"))
        conn.execute("DELETE FROM schema_migration WHERE versao = %s", (version,))
        conn.commit()
        return version


def main() -> None:
    import os

    from app.settings import Settings

    dsn = Settings.from_env().database_url or os.getenv("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL nao configurado.")
    applied = migrate(dsn)
    print({"aplicadas": applied})


if __name__ == "__main__":
    main()
