"""Database failover drill (RDS Multi-AZ does this automatically in the design).

  python scripts/failover.py            stop the primary, promote the standby, time it until the API can write again
  python scripts/failover.py --back     rebuild the old primary from the new one and hand the primary role back
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PSQL = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc '


def compose(*args: str, check: bool = True) -> str:
    r = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True,
                       env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    if check and r.returncode:
        raise SystemExit(r.stderr.strip() or r.stdout)
    return r.stdout.strip()


def sql(service: str, statement: str) -> str:
    return compose("exec", "-T", service, "sh", "-c", f"{PSQL}\"{statement}\"")


def wait(what: str, check, timeout: float = 180) -> float:
    start = time.time()
    while time.time() - start < timeout:
        try:
            if check():
                return time.time() - start
        except (SystemExit, OSError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"timed out waiting for {what}")


def api_ready() -> bool:
    port = os.getenv("API_PORT", "8080")
    with urllib.request.urlopen(f"http://localhost:{port}/health", timeout=3) as r:
        return r.status == 200


def failover() -> None:
    rows_before = int(sql("postgres", "select count(*) from job_log"))
    started = time.time()
    compose("stop", "postgres")                                   # fence the old primary first
    sql("postgres-replica", "select pg_promote(true, 60)")
    wait("a writable database", lambda: sql("postgres-replica", "select pg_is_in_recovery()") == "f")
    wait("the API", api_ready)
    seconds = round(time.time() - started, 1)
    result = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seconds_until_api_healthy": seconds,
              "job_log_rows_before": rows_before,
              "job_log_rows_after": int(sql("postgres-replica", "select count(*) from job_log"))}
    out = ROOT / "results" / "failover.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def clone(target: str, source: str) -> None:
    """Replace target's data directory with a copy of source that follows it."""
    compose("run", "--rm", "--no-deps", "--entrypoint", "sh", "-e", f"SOURCE={source}", target, "-c",
            'rm -rf "$PGDATA"/* && chown postgres "$PGDATA" && chmod 700 "$PGDATA" && '
            'PGPASSWORD="$REPL_PASSWORD" gosu postgres pg_basebackup -h "$SOURCE" -U replicator -D "$PGDATA" -R -X stream')


def failback() -> None:
    compose("stop", "postgres")
    password = os.getenv("REPL_PASSWORD", "change-me-repl")
    compose("run", "--rm", "--no-deps", "-e", f"REPL_PASSWORD={password}", "--entrypoint", "sh", "postgres", "-c",
            'rm -rf "$PGDATA"/* && PGPASSWORD="$REPL_PASSWORD" gosu postgres '
            'pg_basebackup -h postgres-replica -U replicator -D "$PGDATA" -R -X stream')
    compose("up", "-d", "--no-deps", "postgres")
    wait("the old primary to follow", lambda: sql("postgres", "select pg_is_in_recovery()") == "t")
    time.sleep(3)
    compose("stop", "postgres-replica")
    sql("postgres", "select pg_promote(true, 60)")
    clone("postgres-replica", "postgres")
    compose("up", "-d", "--no-deps", "postgres-replica")
    wait("replication", lambda: sql("postgres", "select count(*) from pg_stat_replication") == "1")
    print("primary is 'postgres' again; standby rebuilt")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--back", action="store_true")
    failback() if ap.parse_args().back else failover()
