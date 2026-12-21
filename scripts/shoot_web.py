"""Screenshot the web app with a headless browser (self-check and report figures).

    python scripts/shoot_web.py --out <DOCS_DIR>/evidence/web --pages overview,vms,sandbox [--signup] [--dark]
Signs up a fresh demo company through the real form (or reuses --user/--password), then captures each page at
1440x900 (and 390x844 with --mobile). Uses installed Microsoft Edge when Playwright's Chromium is missing.
"""
from __future__ import annotations

import argparse
import os
import secrets
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
BASE = os.getenv("WEB_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / ".impeccable" / "review"))
    ap.add_argument("--pages", default="overview,vms")
    ap.add_argument("--user")
    ap.add_argument("--password", default="demo-pass-123")
    ap.add_argument("--company", default="Northwind Retail")
    ap.add_argument("--vms", default="40")
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--mobile", action="store_true")
    ap.add_argument("--welcome", action="store_true", help="also capture the welcome page")
    ap.add_argument("--admin", action="store_true", help="store the operator token from .env for the control room")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        ctx = b.new_context(viewport={"width": 390, "height": 844} if a.mobile else {"width": 1440, "height": 900},
                            device_scale_factor=1)
        page = ctx.new_page()
        if a.admin:
            page.add_init_script(f"localStorage.setItem('cw.admin', {os.getenv('ADMIN_TOKEN', '')!r})")
        if a.dark:
            page.add_init_script("localStorage.setItem('cw.theme','dark')")
        page.goto(f"{BASE}/welcome")
        page.wait_for_load_state("networkidle")
        if a.welcome:
            page.screenshot(path=str(out / f"welcome{'-dark' if a.dark else ''}{'-mobile' if a.mobile else ''}.png"))
        if a.user:
            page.get_by_role("tab", name="Sign in").click()
            page.get_by_label("Username or API key").fill(a.user)
            page.get_by_label("Password").fill(a.password)
            page.get_by_role("button", name="Sign in").click()
        else:
            user = "demo-" + secrets.token_hex(3)
            page.get_by_label("Company name").fill(a.company)
            page.get_by_label("Username").fill(user)
            page.get_by_label("Password").fill(a.password)
            page.get_by_role("button", name=f"{a.vms} VMs").click()
            page.get_by_role("button", name="Create company and generate fleet").click()
            time.sleep(1.5)
            page.screenshot(path=str(out / "signup-progress.png"))
            print(f"signed up as {user} / {a.password}")
        page.wait_for_url("**/overview", timeout=180000)
        page.wait_for_load_state("networkidle")
        time.sleep(1.5)
        suffix = ("-dark" if a.dark else "") + ("-mobile" if a.mobile else "")
        for name in a.pages.split(","):
            page.goto(f"{BASE}/{name}", wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass                                   # live pages poll constantly; capture anyway
            time.sleep(3.0)
            page.screenshot(path=str(out / f"{name.replace('/', '_')}{suffix}.png"), full_page=True)
            print(f"captured {name}")
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
