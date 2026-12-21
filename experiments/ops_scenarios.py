"""Stage 7 operational scenarios (docs/OPS_RUNBOOK.md) with an availability probe running during each one.

    python experiments/ops_scenarios.py --only kill_api,rolling_update,backup_restore,postgres_restart

kill_api          docker kill one of 2 api replicas; probe keeps running (nginx fails over); replica restored.
rolling_update    v1.0 -> v1.1 (APP_VERSION + S2 headroom 1.20 -> 1.25) one replica at a time: start new
                  containers with the new config, wait until they serve, stop old ones (graceful SIGTERM);
                  same for workers; analysis re-run shows the behaviour change; then rollback to 1.0.
backup_restore    pg_dump (custom format) of the live DB, restore into a scratch database `cloudwaste_restore`,
                  compare row counts; measures backup and restore time. The live DB is never modified.
postgres_restart  docker compose restart postgres; probe shows the single point of failure and recovery time.
Each writes results/ops_<name>_<ts>.json plus results/probe_ops_<name>_<ts>.csv.
(The worker-kill scenario is experiments/worker_kill_test.py.)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
API = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")
PGUSER, PGDB = os.getenv("POSTGRES_USER", "cloudwaste"), os.getenv("POSTGRES_DB", "cloudwaste")
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
OUT = ROOT / "results"


def sh(*cmd: str, env: dict | None = None, check: bool = True) -> str:
    r = subprocess.run(list(cmd), cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def ids(service: str) -> list[str]:
    return sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
              "--filter", f"label=com.docker.compose.service={service}").split()


def start_probe(name: str, seconds: int) -> tuple[subprocess.Popen, Path]:
    path = OUT / f"probe_ops_{name}_{STAMP}.csv"
    p = subprocess.Popen([sys.executable, str(ROOT / "experiments" / "availability_probe.py"), "--seconds", str(seconds),
                          "--interval", "0.25", "--out", str(path)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    time.sleep(3)
    return p, path


def probe_result(p: subprocess.Popen, path: Path) -> dict:
    p.wait(timeout=900)
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    bad = [r for r in rows if r["status"] != "200"]
    return {"probe_file": path.name, "probe_requests": len(rows), "probe_failed": len(bad),
            "availability_pct": round(100 * (len(rows) - len(bad)) / max(1, len(rows)), 3),
            "first_failure": bad[0]["time"] if bad else None, "last_failure": bad[-1]["time"] if bad else None,
            "hosts_seen": sorted({r["host"] for r in rows if r["host"]}),
            "versions_seen": sorted({r["version"] for r in rows if r["version"]})}


def save(name: str, result: dict) -> None:
    path = OUT / f"ops_{name}_{STAMP}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"wrote {path}")


def scale(service: str, n: int, env: dict | None = None) -> None:
    sh("docker", "compose", "up", "-d", "--no-deps", "--no-recreate", "--scale", f"{service}={n}", service, env=env)


def kill_api() -> None:
    scale("api", 2)
    time.sleep(8)
    p, path = start_probe("kill_api", 60)
    victim = ids("api")[0]
    time.sleep(10)
    t0 = time.time()
    sh("docker", "kill", victim)
    time.sleep(20)
    t1 = time.time()
    scale("api", 2)                                   # reconcile actual < desired (what the autoscaler's min bound does)
    restored = time.time() - t1
    res = probe_result(p, path)
    save("kill_api", {"scenario": "kill one of two api replicas", "killed": victim, "killed_at_offset_s": 13,
                      "seconds_until_reconcile_started": round(t1 - t0, 1), "seconds_to_restore_replica": round(restored, 1),
                      **res})


def wait_version(version: str, timeout: int = 120) -> float:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get(f"{API}/health", timeout=2).json().get("version") == version:
                return time.time() - t0
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"version {version} never answered")


def s2_count(tenant: int) -> dict:
    sql = f"select count(*), coalesce(sum(monthly_saving),0) from recommendations where tenant_id={tenant} and strategy='S2'"
    n, saving = sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", PGDB, "-t", "-A", "-F", ",", "-c", sql).split(",")
    return {"s2_vms": int(n), "s2_saving_usd": float(saving)}


def run_analysis(tenant: int) -> None:
    jid = f"ops-{tenant}-{time.time():.0f}"
    sh("docker", "compose", "exec", "-T", "redis", "redis-cli", "LPUSH", "jobs",
       json.dumps({"kind": "analyze", "tenant_id": tenant, "id": jid, "queued_at": time.time()}))
    t0 = time.time()
    while time.time() - t0 < 180:
        done = sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", PGDB, "-t", "-A", "-c",
                  f"select count(*) from job_log where job_id='{jid}'")
        if done.strip() == "1":
            return
        time.sleep(2)
    raise RuntimeError("analysis job did not finish")


def roll(service: str, env: dict, n: int) -> list[dict]:
    """Replace `n` replicas one at a time: add one new-config container, wait, gracefully stop one old container."""
    steps = []
    old = ids(service)
    for i, victim in enumerate(old):
        t0 = time.time()
        scale(service, n + 1, env)                    # one extra container with the new config
        time.sleep(6)
        sh("docker", "stop", "-t", "20", victim)      # SIGTERM: uvicorn/worker finish in-flight work
        sh("docker", "rm", victim)
        steps.append({"step": i + 1, "replaced": victim[:12], "seconds": round(time.time() - t0, 1)})
    scale(service, n, env)
    return steps


def rolling_update(tenant: int) -> None:
    scale("api", 2); scale("worker", 2)
    time.sleep(8)
    run_analysis(tenant)                           # so that "before" is this version's own result
    before = s2_count(tenant)
    p, path = start_probe("rolling_update", 240)
    new = {"APP_VERSION": "1.1", "S2_HEADROOM": "1.25"}
    t0 = time.time()
    api_steps = roll("api", new, 2)
    worker_steps = roll("worker", new, 2)
    t_update = time.time() - t0
    wait_version("1.1")
    run_analysis(tenant)
    after = s2_count(tenant)
    t1 = time.time()
    old = {"APP_VERSION": "1.0", "S2_HEADROOM": "1.20"}
    rb_api = roll("api", old, 2)
    rb_worker = roll("worker", old, 2)
    t_rollback = time.time() - t1
    wait_version("1.0")
    run_analysis(tenant)
    rolled_back = s2_count(tenant)
    res = probe_result(p, path)
    save("rolling_update", {
        "scenario": "rolling update v1.0 -> v1.1 (S2 headroom 1.20 -> 1.25) and rollback", "tenant": tenant,
        "seconds_update": round(t_update, 1), "seconds_rollback": round(t_rollback, 1),
        "api_steps": api_steps, "worker_steps": worker_steps, "rollback_api_steps": rb_api, "rollback_worker_steps": rb_worker,
        "s2_before_v1_0": before, "s2_after_v1_1": after, "s2_after_rollback_v1_0": rolled_back, **res})


def backup_restore() -> None:
    p, path = start_probe("backup_restore", 30)
    t0 = time.time()
    sh("docker", "compose", "exec", "-T", "postgres", "sh", "-c", f"pg_dump -U {PGUSER} -Fc {PGDB} > /tmp/cw_backup.dump")
    t_dump = time.time() - t0
    size = int(sh("docker", "compose", "exec", "-T", "postgres", "stat", "-c", "%s", "/tmp/cw_backup.dump"))
    sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", "postgres", "-c",
       "DROP DATABASE IF EXISTS cloudwaste_restore")
    sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", "postgres", "-c",
       "CREATE DATABASE cloudwaste_restore")
    t1 = time.time()
    sh("docker", "compose", "exec", "-T", "postgres", "pg_restore", "-U", PGUSER, "-d", "cloudwaste_restore", "-j", "2",
       "/tmp/cw_backup.dump", check=False)        # role-grant warnings are not fatal
    t_restore = time.time() - t1
    counts = {}
    for db in (PGDB, "cloudwaste_restore"):
        counts[db] = {t: int(sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", db, "-t", "-A", "-c",
                                f"select count(*) from {t}")) for t in ("tenants", "vms", "metrics", "metrics_hourly", "findings")}
    sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", "postgres", "-c", "DROP DATABASE cloudwaste_restore")
    sh("docker", "compose", "exec", "-T", "postgres", "rm", "-f", "/tmp/cw_backup.dump")
    res = probe_result(p, path)
    save("backup_restore", {"scenario": "pg_dump -Fc of the live DB, pg_restore into a scratch DB", "seconds_backup": round(t_dump, 1),
                            "backup_bytes": size, "seconds_restore": round(t_restore, 1),
                            "row_counts": counts, "counts_match": counts[PGDB] == counts["cloudwaste_restore"], **res})


def postgres_restart() -> None:
    p, path = start_probe("postgres_restart", 60)
    time.sleep(5)
    t0 = time.time()
    sh("docker", "compose", "restart", "postgres")
    t_restart = time.time() - t0
    while True:
        try:
            if requests.post(f"{API}/v1/ingest", json={"vms": [], "samples": []}, headers={"X-API-Key": "x"}, timeout=3).status_code in (401, 200):
                break
        except Exception:
            pass
        time.sleep(0.5)
    t_db = time.time() - t0
    res = probe_result(p, path)
    save("postgres_restart", {"scenario": "docker compose restart postgres (single DB node)", "seconds_restart_command": round(t_restart, 1),
                              "seconds_until_api_db_path_ok": round(t_db, 1),
                              "note": "probe hits /health, which does not touch the DB; the DB path is checked with an "
                                      "authenticated request (401 = key lookup in Postgres succeeded)", **res})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="kill_api,rolling_update,backup_restore,postgres_restart")
    ap.add_argument("--tenant", type=int, default=0, help="tenant for the rolling-update analysis (default: first kill-* tenant)")
    a = ap.parse_args()
    tenant = a.tenant or int(sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", PGUSER, "-d", PGDB, "-t", "-A", "-c",
                                "select min(id) from tenants where name like 'kill-%'"))
    for name in a.only.split(","):
        {"kill_api": kill_api, "rolling_update": lambda: rolling_update(tenant), "backup_restore": backup_restore,
         "postgres_restart": postgres_restart}[name]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
