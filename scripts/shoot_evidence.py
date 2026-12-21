"""Screenshots of the running tools used as evidence: status page, caught e-mails, Grafana, Prometheus targets.

    python scripts/shoot_evidence.py --out <DOCS_DIR>/evidence/web
The web application's own pages are captured by scripts/shoot_web.py.
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
API = f"http://localhost:{os.getenv('API_PORT', '8080')}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--grafana-from", default="now-20m")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()

        def shot(name: str, url: str, settle: float = 3.0, full: bool = True) -> None:
            page.goto(url, wait_until="domcontentloaded")
            time.sleep(settle)
            page.screenshot(path=str(out / f"{name}.png"), full_page=full)
            print("captured", name, flush=True)

        shot("status", f"{API}/status")
        shot("mail", "http://localhost:8025")
        page.locator(".message").first.click()                 # open the newest message
        time.sleep(2)
        page.screenshot(path=str(out / "mail_message.png"))
        shot("prometheus_targets", "http://localhost:9090/targets", 5.0)

        page.goto("http://localhost:3000/login")
        page.locator("input[name=user]").fill(os.getenv("GRAFANA_ADMIN_USER", "admin"))
        page.locator("input[name=password]").fill(os.getenv("GRAFANA_ADMIN_PASSWORD", "change-me-grafana"))
        page.locator("button[type=submit]").click()
        page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
        page.goto("http://localhost:3000/api/search?type=dash-db")
        uid = page.evaluate("() => JSON.parse(document.body.innerText)[0].uid")
        page.set_viewport_size({"width": 1440, "height": 1400})
        shot("grafana", f"http://localhost:3000/d/{uid}?kiosk&from={a.grafana_from}&to=now", 10.0, False)
        browser.close()


if __name__ == "__main__":
    main()
