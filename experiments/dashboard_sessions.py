"""Stage 7 item 5: real Streamlit sessions -> memory per session and page-load time vs concurrent sessions.

    python experiments/dashboard_sessions.py --password <pw> --steps 1,5,10,20,40

For each step N: open N signed-in browser sessions (headless Edge contexts, kept open), then read the dashboard
container's memory with `docker stats`. The dashboard container is restarted before the run so the baseline is clean.
Writes results/dashboard_sessions_<ts>.csv and prints the fitted MB per session (least squares on the steps).
The design assumed 0.4 GB per session and ~5 sessions per dashboard task (Assignment 2).
"""
from __future__ import annotations

import argparse
import csv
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


def dash_mem_mb() -> float:
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "dashboard" in line.split()[0]:
            used = line.split()[1]
            num = float("".join(c for c in used if c in "0123456789."))
            return num * (1024 if "GiB" in used else 1 if "MiB" in used else 1 / 1024)
    raise RuntimeError("dashboard container not found")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--user", default="dash-analyst")
    ap.add_argument("--password", required=True)
    ap.add_argument("--steps", default="1,5,10,20,40")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--timeout", type=int, default=180000)
    a = ap.parse_args()
    steps = [int(x) for x in a.steps.split(",")]
    subprocess.run(["docker", "compose", "restart", "dashboard"], cwd=ROOT, capture_output=True, check=True)
    time.sleep(15)
    base = dash_mem_mb()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rows = [{"sessions": 0, "dashboard_mem_mb": round(base, 1), "load_p50_s": "", "load_max_s": "", "load_p95_all_s": "", "failed": 0}]
    print(f"baseline {base:.1f} MB", flush=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel or None, headless=True)
        pages, loads, failed = [], [], 0
        for n in steps:
            step_loads = []
            while len(pages) < n:
                ctx = browser.new_context(viewport={"width": 1400, "height": 900})
                page = ctx.new_page()
                try:
                    f_s, p_s = login(page, a.url, a.user, a.password, a.timeout)
                    step_loads.append(f_s + p_s)
                except Exception as e:                    # count, keep going
                    failed += 1
                    print(f"session {len(pages) + 1} failed: {str(e)[:120]}", flush=True)
                pages.append((ctx, page))
            time.sleep(10)
            mem = dash_mem_mb()
            loads += step_loads
            rows.append({"sessions": n, "dashboard_mem_mb": round(mem, 1),
                         "load_p50_s": round(statistics.median(step_loads), 2) if step_loads else "",
                         "load_max_s": round(max(step_loads), 2) if step_loads else "",
                         "load_p95_all_s": round(pct(loads, 0.95), 2) if loads else "", "failed": failed})
            print(rows[-1], flush=True)
        for ctx, _ in pages:
            ctx.close()
        browser.close()
    # marginal cost per session: fit over N >= 1 (N = 0 is before the app and its shared cache were loaded)
    xs = [r["sessions"] for r in rows if r["sessions"] >= 1]
    ys = [r["dashboard_mem_mb"] for r in rows if r["sessions"] >= 1]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    out = ROOT / "results" / f"dashboard_sessions_{stamp}.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
        f.write(f"# fitted_mb_per_session,{slope:.2f}\n# baseline_mb,{base:.1f}\n")
    print(f"fitted memory per session: {slope:.1f} MB (design assumption 400 MB); wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
