"""Stage 4 / Stage 7 ops evidence: kill a worker mid-job and prove that no job is lost.

    python experiments/worker_kill_test.py --tenant-prefix kill --jobs 12 --workers 2

Steps: scale `worker` to N, enqueue `--jobs` analyse/what-if jobs with known ids for the given tenants, wait until a
worker is processing, `docker kill` that worker container, then wait until every job id appears in `job_log` with
status ok (the orphan reaper requeues the killed worker's job once its heartbeat expires). Writes
results/worker_kill_<ts>.json and restores the worker count. Exit code 1 if any job is lost.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import redis

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from libs import queue as Q  # noqa: E402

DB = (f"postgresql://{os.getenv('POSTGRES_USER', 'cloudwaste')}:{os.getenv('POSTGRES_PASSWORD', 'change-me')}"
      f"@127.0.0.1:{os.getenv('POSTGRES_PORT', '5432')}/{os.getenv('POSTGRES_DB', 'cloudwaste')}")
REDIS = f"redis://127.0.0.1:{os.getenv('REDIS_PORT', '6379')}/0"


def sh(*args: str) -> str:
    return subprocess.run(list(args), capture_output=True, text=True, cwd=ROOT, check=False).stdout.strip()


def scale_workers(n: int) -> None:
    subprocess.run(["docker", "compose", "up", "-d", "--no-recreate", "--scale", f"worker={n}", "worker"],
                   cwd=ROOT, capture_output=True, check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant-prefix", default="kill")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--restore-workers", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()

    with psycopg.connect(DB) as c:
        tenants = [r[0] for r in c.execute("SELECT id FROM tenants WHERE name LIKE %s ORDER BY id", (a.tenant_prefix + "-%",))]
    if not tenants:
        print(f"no tenants named {a.tenant_prefix}-*; seed first: python scripts/seed_db.py --vms 400 --tenants 4 --prefix {a.tenant_prefix}")
        return 2
    scale_workers(a.workers)
    time.sleep(8)
    rds = redis.Redis.from_url(REDIS, decode_responses=True)
    ids = []
    t_start = time.time()
    for i in range(a.jobs):
        job = {"kind": "whatif" if i % 2 else "analyze", "tenant_id": tenants[i % len(tenants)], "strategy": "S2"}
        Q.enqueue(rds, job)
        ids.append(job["id"])

    victim_key = None
    deadline = time.time() + 60
    while time.time() < deadline and not victim_key:
        for key in rds.scan_iter(match=Q.PROCESSING_PREFIX + "*"):
            if rds.llen(key) and any(json.loads(x).get("id") in ids for x in rds.lrange(key, 0, -1)):
                victim_key = key
                break
        time.sleep(0.2)
    if not victim_key:
        print("no worker picked a job within 60 s")
        return 2
    victim_host = victim_key[len(Q.PROCESSING_PREFIX):].split(":")[0]
    victim_job = json.loads(rds.lrange(victim_key, 0, -1)[0])["id"]
    container = next(n for n in sh("docker", "ps", "--format", "{{.Names}}").splitlines()
                     if "worker" in n and sh("docker", "inspect", "-f", "{{.Config.Hostname}}", n) == victim_host)
    t_kill = time.time()
    sh("docker", "kill", container)
    print(f"killed {container} (host {victim_host}) while it was processing job {victim_job}")

    done: dict[str, dict] = {}
    while time.time() < t_kill + a.timeout and len(done) < len(ids):
        with psycopg.connect(DB) as c:
            for jid, status, worker, attempts, fin in c.execute(
                    "SELECT job_id, status, worker, attempts, finished_at FROM job_log WHERE job_id = ANY(%s) AND status='ok'", (ids,)):
                done[jid] = {"status": status, "worker": worker, "attempts": attempts, "finished_at": fin.isoformat()}
        time.sleep(2)
    t_end = time.time()
    qs = Q.queue_stats(rds)
    lost = [j for j in ids if j not in done]
    victim = done.get(victim_job, {})
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(), "jobs": len(ids), "workers": a.workers,
        "killed_container": container, "killed_job_id": victim_job,
        "killed_job_completed_by": victim.get("worker"), "killed_job_attempts": victim.get("attempts"),
        "seconds_kill_to_killed_job_done": round(
            datetime.fromisoformat(victim["finished_at"]).timestamp() - t_kill, 1) if victim else None,
        "seconds_total": round(t_end - t_start, 1), "completed": len(done), "lost": len(lost), "lost_ids": lost,
        "queue_after": qs,
        "heartbeat_ttl_s": int(os.getenv("WORKER_HEARTBEAT_TTL", "30")), "reap_interval_s": int(os.getenv("WORKER_REAP_INTERVAL", "60")),
    }
    scale_workers(a.restore_workers)
    out = ROOT / "results" / f"worker_kill_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"wrote {out}")
    return 1 if lost else 0


if __name__ == "__main__":
    raise SystemExit(main())
