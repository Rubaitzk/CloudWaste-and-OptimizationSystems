"""Page-load time in a real browser while N other dashboard sessions are signed in and reloading.

    python experiments/dashboard_concurrency.py --password <pw> --steps 8,32,120

N is the design's dashboard load (Assignment 2: 8 Low, 32 Normal, 120 Peak). The N sessions come from dashboard_ws.py
(websocket sessions, run in a container); the timed loads are fresh Edge contexts on the host. Dashboard copies are
restarted once, then one browser load warms them up and is not counted. Writes results/dashboard_concurrency_<ts>.json.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
from dashboard_load import login, pct  # noqa: E402


def timed_load(browser, a) -> float:
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    try:
        form, after = login(ctx.new_page(), a.url, a.user, a.password, a.timeout)
        return form + after
    finally:
        ctx.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--user", default="dash-analyst")
    ap.add_argument("--password", required=True)
    ap.add_argument("--steps", default="8,32,120")
    ap.add_argument("--loads", type=int, default=20)
    ap.add_argument("--think", type=float, default=60.0)
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--timeout", type=int, default=60000)
    a = ap.parse_args()
    env = dict(os.environ, DASH_PASSWORD=a.password)
    subprocess.run(["docker", "compose", "restart", "dashboard"], cwd=ROOT, capture_output=True, check=True)
    time.sleep(15)
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel or None, headless=True)
        warmup = timed_load(browser, a)
        print(f"warm-up load after restart (not counted): {warmup:.2f}s", flush=True)
        for n in [int(x) for x in a.steps.split(",")]:
            ramp = 0.5
            hold = a.loads * 6 + 30
            bg = subprocess.Popen(
                ["docker", "compose", "run", "--rm", "--no-deps", "-T", "-v", "./experiments:/exp", "-e", "DASH_PASSWORD",
                 "dashboard", "python", "/exp/dashboard_ws.py", "--sessions", str(n), "--think", str(a.think),
                 "--ramp", str(ramp), "--hold", str(hold)],
                cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            background = []
            for line in bg.stdout:
                background.append(line.rstrip())
                if line.startswith("READY"):
                    break
            loads, failed, started = [], 0, time.time()
            for _ in range(a.loads):
                try:
                    loads.append(timed_load(browser, a))
                except Exception as e:                    # count, keep going
                    failed += 1
                    print(f"browser load failed: {str(e)[:120]}", flush=True)
            measured_s = time.time() - started
            background += [ln.rstrip() for ln in bg.communicate()[0].splitlines()]
            row = {"sessions": n, "browser_loads": len(loads), "failed_loads": failed,
                   "median_s": round(statistics.median(loads), 2), "p95_s": round(pct(loads, 0.95), 2),
                   "max_s": round(max(loads), 2), "measured_within_hold": measured_s <= hold,
                   "background": [ln for ln in background if ln]}
            results.append(row)
            print(json.dumps(row), flush=True)
        browser.close()
    out = ROOT / "results" / f"dashboard_concurrency_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps({"think_time_s": a.think, "warmup_load_s": round(warmup, 2), "target_p95_s": 3,
                               "steps": results}, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
