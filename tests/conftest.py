"""Shared pytest fixtures: a throwaway Postgres database for integration tests (marked `integration`).

The database is created on the running Postgres (published on 127.0.0.1:POSTGRES_PORT by docker-compose.yml), all
migrations are applied once, and the database is dropped at the end of the session. When Postgres is unreachable the
integration tests are skipped (so the unit tests still run anywhere).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_dotenv(path: Path) -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv(ROOT / ".env")

TEST_DB_NAME = "cloudwaste_test"


def base_url(dbname: str) -> str:
    user = os.environ.get("POSTGRES_USER", "cloudwaste")
    pw = os.environ.get("POSTGRES_PASSWORD", "change-me")
    port = os.environ.get("POSTGRES_PORT", "5432")
    return f"postgresql://{user}:{pw}@127.0.0.1:{port}/{dbname}"


@pytest.fixture(scope="session")
def test_db_url():
    import psycopg
    from db.migrate import run_migrations

    try:
        admin = psycopg.connect(base_url("postgres"), autocommit=True, connect_timeout=3)
    except Exception as e:                           # no Postgres -> skip integration tests
        pytest.skip(f"Postgres not reachable on 127.0.0.1: {e}")
    with admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    url = base_url(TEST_DB_NAME)
    run_migrations(url)
    yield url
    try:
        with psycopg.connect(base_url("postgres"), autocommit=True, connect_timeout=5) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)')
    except Exception:
        pass
