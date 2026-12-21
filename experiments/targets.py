"""Two Table 3 targets that had not been measured.

  ingestion lag   sample timestamp -> analysed result readable on the standby that the dashboard reads (target < 2 min)
  what-if         POST /v1/whatif -> finished run, for a tenant with 200 VMs and 14 days of history (target < 20 s)

Run it while the Normal load of experiments/ramp.py is running:   python experiments/targets.py
Writes results/targets_<ts>.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT))
from ramp import ADMIN, API, pctl  # noqa: E402  (also loads .env)
from libs import simcore  # noqa: E402

FIELDS = ("vm_id", "instance_type", "env", "owner", "seed", "profile", "need_cpu", "need_mem", "phase")


def standby(statement: str) -> str:
    return subprocess.run(["docker", "compose", "exec", "-T", "postgres-replica", "sh", "-c",
                           f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{statement}"'],
                          cwd=ROOT, capture_output=True, text=True, check=True,
                          env={**os.environ, "MSYS_NO_PATHCONV": "1"}).stdout.strip()


def jobs_done(tenant: int, kind: str, since: float) -> int:
    return int(standby(f"select count(*) from job_log where tenant_id={tenant} and kind='{kind}' and status='ok' "
                       f"and finished_at > to_timestamp({since})"))


def tenant(s: requests.Session, name: str, vms: int, days: float) -> tuple[int, str, list]:
    r = s.post(f"{API}/v1/admin/tenants", params={"name": name, "plan": "growth"}, headers={"X-Admin-Token": ADMIN}, timeout=30)
    r.raise_for_status()
    tid, key = r.json()["tenant_id"], r.json()["api_key"]
    fleet = simcore.make_fleet(vms, tid)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    batch, inventory = [], [{k: v[k] for k in FIELDS} for v in fleet]
    for i in range(int(days * 288), 0, -1):
        ts = now - timedelta(minutes=5 * i)
        batch += [{"vm_id": v["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m}
                  for v in fleet for c, m in [simcore.sample(v, ts)]]
        if len(batch) >= 10_000 or i == 1:
            s.post(f"{API}/v1/ingest", json={"vms": inventory, "samples": batch}, headers={"X-API-Key": key},
                   timeout=120).raise_for_status()
            batch, inventory = [], []
    return tid, key, fleet


def measure(since: float, tid: int, kind: str, limit: float) -> float:
    while time.time() - since < limit:
        if jobs_done(tid, kind, since):
            return time.time() - since
        time.sleep(0.5)
    raise SystemExit(f"no {kind} job finished within {limit} s")


def main() -> None:
    s, stamp = requests.Session(), datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    small = [tenant(s, f"lag-{stamp}-{i}", 50, 1 / 24) for i in range(20)]
    time.sleep(70)                                   # past the once-a-minute analysis limit, like a 5-minute tick
    lags = []
    for tid, key, fleet in small:
        ts = datetime.now(timezone.utc)
        body = {"vms": [], "samples": [{"vm_id": v["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m}
                                       for v in fleet for c, m in [simcore.sample(v, ts)]]}
        s.post(f"{API}/v1/ingest", json=body, headers={"X-API-Key": key}, timeout=60).raise_for_status()
        lags.append(measure(ts.timestamp(), tid, "analyze", 300))
    big_id, big_key, _ = tenant(s, f"whatif200-{stamp}", 200, 14)
    time.sleep(30)
    runs = []
    for i in range(12):
        since = time.time()
        s.post(f"{API}/v1/whatif", json={"strategy": ["S1", "S2", "S3"][i % 3]}, headers={"X-API-Key": big_key},
               timeout=60).raise_for_status()
        runs.append(measure(since, big_id, "whatif", 300))
    result = {"at": stamp,
              "ingestion_lag_s": {"n": len(lags), "median": round(sorted(lags)[len(lags) // 2], 2),
                                  "p95": pctl(lags, 0.95) / 1000, "max": round(max(lags), 2), "target": 120},
              "whatif_200_vms_s": {"n": len(runs), "median": round(sorted(runs)[len(runs) // 2], 2),
                                   "p95": pctl(runs, 0.95) / 1000, "max": round(max(runs), 2), "target": 20}}
    (ROOT / "results" / f"targets_{stamp}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
