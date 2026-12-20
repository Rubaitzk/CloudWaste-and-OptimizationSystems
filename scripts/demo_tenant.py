"""Create a ready-to-demo tenant through the public API (used by `python tasks.py demo` / scripts/demo.sh).

    python scripts/demo_tenant.py [--name demo] [--vms 40] [--days 14]

Creates (or re-keys) tenant <name> on the Growth plan, back-fills <days> of 5-minute samples for an Assignment 1-style
fleet with the deterministic simcore model (so what-if runs re-simulate), creates dashboard users
<name>-analyst / <name>-viewer / <name>-billing, queues an S2 what-if, and writes the API key + passwords to
results/demo_credentials.txt (gitignored). Nothing is printed except where the file is.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from libs import simcore  # noqa: E402

API = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")


def wait_api(timeout: int = 120) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get(f"{API}/health", timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise SystemExit(f"API not healthy at {API}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="demo")
    ap.add_argument("--vms", type=int, default=40)
    ap.add_argument("--days", type=float, default=14)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    wait_api()
    s = requests.Session()
    r = s.post(f"{API}/v1/admin/tenants", params={"name": a.name, "plan": "growth"}, headers={"X-Admin-Token": ADMIN}, timeout=30)
    r.raise_for_status()
    key = r.json()["api_key"]
    h = {"X-API-Key": key}
    fleet = simcore.make_fleet(a.vms, a.seed)
    vms = [{k: v[k] for k in ("vm_id", "instance_type", "env", "owner", "seed", "profile", "need_cpu", "need_mem", "phase")} for v in fleet]
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % 5)
    steps = int(a.days * 24 * 12)
    buf, first = [], True
    for i in range(steps, -1, -1):
        ts = now - timedelta(minutes=5 * i)
        for vm in fleet:
            c, m = simcore.sample(vm, ts)
            buf.append({"vm_id": vm["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m})
        if len(buf) >= 20000 or i == 0:
            s.post(f"{API}/v1/ingest", json={"vms": vms if first else [], "samples": buf}, headers=h, timeout=120).raise_for_status()
            buf, first = [], False
    pw = secrets.token_urlsafe(9)
    users = []
    for role in ("analyst", "viewer", "billing"):
        resp = s.post(f"{API}/v1/users", json={"username": f"{a.name}-{role}", "password": pw, "role": role}, headers=h, timeout=30)
        if resp.status_code in (200, 409):
            users.append(f"{a.name}-{role}")
    time.sleep(70)                                   # analysis throttle (ANALYSIS_MIN_INTERVAL) -> final analysis on full history
    s.post(f"{API}/v1/ingest", json={"vms": [], "samples": [{"vm_id": fleet[0]["vm_id"], "ts": datetime.now(timezone.utc).isoformat(),
                                                            "cpu": 5.0, "mem": 20.0}]}, headers=h, timeout=30)
    s.post(f"{API}/v1/whatif", json={"strategy": "S2"}, headers=h, timeout=30)
    out = ROOT / "results" / "demo_credentials.txt"
    out.write_text(
        f"tenant: {a.name}\napi_key (dashboard login as tenant admin, or X-API-Key header): {key}\n"
        f"dashboard users (password for all): {', '.join(users)} / {pw}\n"
        "(existing users keep their earlier password; re-run with --name <new> for a fresh tenant)\n"
        f"dashboard: http://localhost:8501   API docs: {API}/docs\n", encoding="utf-8")
    print(f"demo tenant '{a.name}' ready: {a.vms} VMs x {a.days:g} days; credentials in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
