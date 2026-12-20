"""Stage 3: measure dashboard page-load time with a real headless browser, and demonstrate role gating.

    python experiments/dashboard_load.py --user dash-analyst --password ... --loads 20
    python experiments/dashboard_load.py --roles dash-viewer,dash-analyst,dash-billing --password ...

Each load = fresh browser context -> open the dashboard -> sign in -> wait until the fleet KPIs ("VMs monitored")
are rendered. Times are wall-clock from navigation start. Writes results/dashboard_load.csv (one row per load, appended)
and, with --roles, results/dashboard_roles_<ts>.json (which tabs/actions each role sees).
Uses the installed Microsoft Edge (`--channel msedge`) when Playwright's own Chromium is not downloaded.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def login(page, url: str, user: str, password: str, timeout_ms: int) -> tuple[float, float]:
    """Returns (seconds to a usable login form, seconds from 'Sign in' to the fully rendered dashboard)."""
    t0 = time.perf_counter()
    page.goto(url)
    page.get_by_label("API key or username").wait_for(timeout=timeout_ms)
    t1 = time.perf_counter()
    page.get_by_label("API key or username").fill(user)
    page.get_by_label("Password (leave blank when using an API key)").fill(password)
    t2 = time.perf_counter()
    page.get_by_role("button", name="Sign in").click()
    page.get_by_text("VMs monitored").wait_for(timeout=timeout_ms)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=timeout_ms)
    t3 = time.perf_counter()
    if "Traceback" in page.inner_text("body"):
        raise RuntimeError("dashboard rendered a Python traceback - fix the app before measuring")
    return t1 - t0, t3 - t2


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--user", default="dash-analyst")
    ap.add_argument("--password", required=True)
    ap.add_argument("--loads", type=int, default=20)
    ap.add_argument("--vms", type=int, default=1500, help="VM count of the tenant (recorded only)")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--roles", default="", help="comma-separated usernames to check role gating instead of timing")
    ap.add_argument("--timeout", type=int, default=60000)
    a = ap.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel or None, headless=True)
        if a.roles:
            report = {}
            for user in a.roles.split(","):
                ctx = browser.new_context(viewport={"width": 1400, "height": 900})
                page = ctx.new_page()
                login(page, a.url, user, a.password, a.timeout)
                tabs = [t.inner_text() for t in page.get_by_role("tab").all()]
                body = page.inner_text("body")
                page.get_by_role("tab", name="What-if").click()
                page.get_by_text("A what-if re-runs").wait_for(timeout=a.timeout)
                time.sleep(1)
                whatif_body = page.inner_text("body")
                report[user] = {
                    "role_caption": next((ln for ln in body.splitlines() if "role:" in ln), ""),
                    "tabs": tabs,
                    "csv_export_visible": "Export findings (CSV)" in body,
                    "pdf_export_visible": "Prepare PDF report" in body,
                    "whatif_button_visible": "Run what-if with" in whatif_body,
                    "usage_tab_visible": "Usage & invoice" in tabs,
                }
                ctx.close()
            out = ROOT / "results" / f"dashboard_roles_{stamp}.json"
            out.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
            print(f"wrote {out}")
            browser.close()
            return 0

        forms, pages = [], []
        for i in range(a.loads):
            ctx = browser.new_context(viewport={"width": 1400, "height": 900})
            page = ctx.new_page()
            try:
                f_s, p_s = login(page, a.url, a.user, a.password, a.timeout)
                forms.append(f_s); pages.append(p_s)
                print(f"load {i + 1}: login form {f_s:.2f}s, dashboard after sign-in {p_s:.2f}s", flush=True)
            finally:
                ctx.close()
        browser.close()

    out = ROOT / "results" / "dashboard_load.csv"
    new = not out.exists()
    with open(out, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["run", "load", "vms", "user", "login_form_s", "dashboard_after_signin_s", "total_s"])
        for i, (f_s, p_s) in enumerate(zip(forms, pages), 1):
            w.writerow([stamp, i, a.vms, a.user, round(f_s, 3), round(p_s, 3), round(f_s + p_s, 3)])
    totals = [f + g for f, g in zip(forms, pages)]
    for label, xs in (("login form", forms), ("dashboard after sign-in", pages), ("total", totals)):
        print(f"{label}: loads={len(xs)} median={statistics.median(xs):.2f}s p95={pct(xs, 0.95):.2f}s max={max(xs):.2f}s "
              f"(target p95 < 3 s: {'PASS' if pct(xs, 0.95) < 3 else 'FAIL'})")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
