"""Settings in docker-compose.yml that keep the system up.

PostgreSQL must not be process 1 in its container: under load the health check can time out, the orphaned
`pg_isready` is handed to process 1, and PostgreSQL treats its exit code as a crashed backend and restarts.
"""
from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text(encoding="utf-8"))


def test_database_containers_have_an_init_process():
    for name in ("postgres", "postgres-replica"):
        assert COMPOSE["services"][name].get("init") is True, name
