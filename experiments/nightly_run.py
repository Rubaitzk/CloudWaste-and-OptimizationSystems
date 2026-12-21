"""Duration of the nightly analysis of every tenant at the three design sizes (targets 5 / 15 / 30 minutes).

Run against an empty stack:   python experiments/nightly_run.py
Loads 14 days of 5-minute samples with scripts/seed_db.py in three steps (350, 1,500 and 5,000 VMs in tenants of 50),
starts the nightly run through POST /v1/admin/run/analyze after each step and times it until every tenant is analysed.
Writes results/nightly_<ts>.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
from ramp import ADMIN, API  # noqa: E402  (also loads .env)

STEPS = [("low", 350, 300), ("normal", 1500, 900), ("peak", 5000, 1800)]


def sql(statement: str) -> str:
    return subprocess.run(["docker", "compose", "exec", "-T", "postgres", "sh", "-c",
                           f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{statement}"'], cwd=ROOT,
                          capture_output=True, text=True, check=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"}
                          ).stdout.strip()


def main() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result: dict = {"at": stamp, "history_days": 14, "vms_per_tenant": 50, "runs": []}
    loaded = 0
    for i, (name, vms, target_s) in enumerate(STEPS):
        add = vms - loaded
        subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_db.py"), "--vms", str(add), "--tenants", str(add // 50),
                        "--days", "14", "--seed", str(31 + i), "--prefix", "night", "--rollup-now"], cwd=ROOT, check=True,
                       capture_output=True, text=True)
        loaded = vms
        time.sleep(30)
        since = time.time()
        r = requests.post(f"{API}/v1/admin/run/analyze", headers={"X-Admin-Token": ADMIN}, timeout=60)
        r.raise_for_status()
        queued = r.json()["queued"]
        while True:
            done = int(sql(f"select count(*) from job_log where kind='analyze' and finished_at > to_timestamp({since})"))
            if done >= queued or time.time() - since > 2 * target_s:
                break
            time.sleep(2)
        seconds = round(time.time() - since, 1)
        failed = int(sql(f"select count(*) from job_log where kind='analyze' and status<>'ok' and finished_at > to_timestamp({since})"))
        workers = subprocess.run(["docker", "compose", "ps", "-q", "worker"], cwd=ROOT, capture_output=True,
                                 text=True).stdout.split()
        result["runs"].append({"scenario": name, "vms": vms, "tenants": queued, "workers": len(workers),
                               "jobs_done": done, "jobs_failed": failed, "seconds": seconds, "target_s": target_s})
        print(result["runs"][-1], flush=True)
        (ROOT / "results" / f"nightly_{stamp}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
