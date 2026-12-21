"""A 1,500-VM tenant with a dashboard analyst, for the page-load measurements.

    python experiments/dashboard_tenant.py          # prints the password for experiments/dashboard_sessions.py
"""
from __future__ import annotations

import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
from nightly_run import ADMIN, API, sql  # noqa: E402


def main() -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_db.py"), "--vms", "1500", "--tenants", "1", "--days", "14",
                    "--seed", "77", "--prefix", "dash", "--rollup-now"], cwd=ROOT, check=True, capture_output=True, text=True)
    tid = int(sql("select id from tenants where name='dash-77-0'"))
    r = requests.post(f"{API}/v1/admin/tenants/{tid}/rotate-key", headers={"X-Admin-Token": ADMIN}, timeout=30)
    r.raise_for_status()
    password = secrets.token_urlsafe(9)
    requests.post(f"{API}/v1/users", json={"username": "dash-analyst", "password": password, "role": "analyst"},
                  headers={"X-API-Key": r.json()["api_key"]}, timeout=30).raise_for_status()
    since = time.time()
    requests.post(f"{API}/v1/admin/run/analyze", headers={"X-Admin-Token": ADMIN}, timeout=60).raise_for_status()
    while not int(sql(f"select count(*) from job_log where tenant_id={tid} and kind='analyze' and status='ok' "
                      f"and finished_at > to_timestamp({since})")):
        time.sleep(2)
    print(json.dumps({"tenant_id": tid, "password": password}))


if __name__ == "__main__":
    main()
