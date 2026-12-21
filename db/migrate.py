"""Forward-only SQL migration runner for db/migrations/*.sql.

- Applied versions are recorded in `schema_migrations(version, applied_at)`.
- A Postgres session advisory lock serialises concurrent starters (API replicas, workers, the loader), so several
  processes can start at the same time: one applies the pending migrations, the others wait and then see them as done.
- Each migration runs in its own transaction (all-or-nothing).

CLI:  python db/migrate.py     (uses DATABASE_URL, or the default local URL)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
LOCK_KEY = 424243
DEFAULT_URL = "postgresql://cloudwaste:change-me@127.0.0.1:5432/cloudwaste"   # host CLI use; 127.0.0.1 avoids slow localhost fallback on Windows


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


def run_migrations(database_url_: str | None = None) -> list[str]:
    """Apply all pending migrations in version order. Returns the versions applied by this call."""
    url = database_url_ or database_url()
    applied: list[str] = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                version = path.stem
                if version in done:
                    continue
                sql = path.read_text(encoding="utf-8")
                with conn.transaction():
                    conn.execute(sql)
                    conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (version,))
                applied.append(version)
            _sync_app_role(conn)
            _sync_replication_role(conn)
        finally:
            try:
                conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
            except Exception:
                pass
    return applied


def _sync_replication_role(conn) -> None:
    """Login used by the standby database (REPL_PASSWORD)."""
    pw = os.getenv("REPL_PASSWORD")
    if not pw:
        return
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'replicator'").fetchone():
        conn.execute("CREATE ROLE replicator")
    conn.execute(sql.SQL("ALTER ROLE replicator WITH REPLICATION LOGIN PASSWORD {}").format(sql.Literal(pw)))


def _sync_app_role(conn) -> None:
    """Give the non-superuser application role a login password from CW_APP_PASSWORD after migrations create it."""
    pw = os.getenv("CW_APP_PASSWORD")
    if not pw:
        return
    role = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'cw_app'").fetchone()
    if role:
        conn.execute(sql.SQL("ALTER ROLE cw_app WITH LOGIN PASSWORD {}").format(sql.Literal(pw)))


def main() -> int:
    applied = run_migrations()
    print("migrations applied:" + (", ".join(applied) if applied else " none (up to date)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
