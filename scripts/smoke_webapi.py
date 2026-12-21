"""Smoke test of the web app API against the running stack: sign-up -> fleet generation -> every web endpoint.

    python scripts/smoke_webapi.py [--vms 40]
Creates one disposable company and deletes it at the end (confirmation-token delete flow).
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from libs.security import totp  # noqa: E402
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
API = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vms", type=int, default=40)
    ap.add_argument("--keep", action="store_true", help="do not delete the company at the end")
    a = ap.parse_args()
    s = requests.Session()
    user = "smoke-" + secrets.token_hex(3)
    t0 = time.time()
    r = s.post(f"{API}/v1/signup", json={"company": "Smoke Test Ltd", "username": user, "password": "smoke-pass-123",
                                         "vms": a.vms, "devtest_share": 0.3})
    r.raise_for_status()
    me = r.json()
    s.headers["Authorization"] = f"Bearer {me['token']}"
    print("signup", {k: me[k] for k in ("tenant_id", "tenant", "plan", "role")})
    # managing (users, keys, delete) is refused until two-step sign-in is on
    refused = s.post(f"{API}/v1/tenant/rotate-key").status_code
    secret = s.post(f"{API}/v1/auth/mfa/setup").json()["secret"]
    s.post(f"{API}/v1/auth/mfa/enable", json={"code": totp(secret)}).raise_for_status()
    again = requests.post(f"{API}/v1/auth/login", json={"identifier": user, "password": "smoke-pass-123"}).json()
    print("two-step sign-in", {"manage_before": refused, "login_without_code": again})
    if refused != 403 or not again.get("mfa_required"):
        return 1
    while True:
        st = s.get(f"{API}/v1/signup/status").json()
        print(f"  {time.time() - t0:5.1f}s {st}")
        if st.get("stage") == "ready":
            break
        if time.time() - t0 > 300:
            print("timeout")
            return 1
        time.sleep(3)
    ready = time.time() - t0
    checks = {}
    ov = s.get(f"{API}/v1/overview").json()
    checks["overview"] = (ov["monthly_spend"] > 0, f"spend ${ov['monthly_spend']:,.2f}, waste ${ov['waste_cost']:,.2f}, best {ov['best_combined']}")
    vms = s.get(f"{API}/v1/vms").json()
    checks["vms"] = (len(vms) == a.vms, f"{len(vms)} VMs, first {vms[0]['vm_id']} {vms[0]['classification']}")
    d = s.get(f"{API}/v1/vms/{vms[0]['vm_id']}").json()
    checks["vm_detail"] = (len(d["hourly"]) > 0, f"{len(d['hourly'])} hourly points, reasons: {d['reasons'][0][:70]}")
    sb = s.post(f"{API}/v1/sandbox", json={"sizing": "S2", "schedule": True, "frontier": True}).json()
    checks["sandbox"] = ("summary" in sb, f"{sb['summary']} in {sb['ms']} ms, frontier {len(sb['frontier'])} points")
    sb2 = s.post(f"{API}/v1/sandbox", json={"sizing": "S1", "schedule": False, "thresholds": {"s1_guard": 70}}).json()
    checks["sandbox_s1"] = ("summary" in sb2, f"{sb2['summary']}")
    w = s.post(f"{API}/v1/whatif/custom", json={"sizing": "S2", "schedule": True})
    checks["whatif_custom_queued"] = (w.status_code == 200, w.text[:80])
    for _ in range(60):
        runs = s.get(f"{API}/v1/whatif").json()
        if runs:
            break
        time.sleep(2)
    checks["whatif_result"] = (bool(runs), f"{runs[0]['simulation_mode']} {runs[0]['cost_before']} -> {runs[0]['cost_after']}, risk {runs[0]['perf_risk_after_pct']}" if runs else "none")
    pr = s.get(f"{API}/v1/prices").json()
    checks["prices"] = (len(pr["aws"]["instances"]) > 10, f"{len(pr['aws']['instances'])} AWS instances, plan {pr['plan']}, published {pr['aws'].get('published')}")
    us = s.get(f"{API}/v1/usage")
    checks["usage"] = (us.status_code == 200, us.text[:90])
    ss = s.get(f"{API}/v1/system/status").json()
    checks["system_status"] = (len(ss["workers"]) >= 1, f"api {ss['api_replicas']}, workers {len(ss['workers'])}, queue {ss['queue']}")
    ar = s.get(f"{API}/v1/system/architecture").json()
    checks["architecture"] = (len(ar["components"]) == 8, f"{len(ar['components'])} components")
    us_ = s.get(f"{API}/v1/users").json()
    checks["users"] = (len(us_) == 1, str(us_)[:80])
    # role gate: create a viewer and check it cannot run a what-if
    s.post(f"{API}/v1/users", json={"username": user + "-v", "password": "viewer-pass-1", "role": "viewer"}).raise_for_status()
    v = requests.post(f"{API}/v1/auth/login", json={"identifier": user + "-v", "password": "viewer-pass-1"}).json()
    vw = requests.post(f"{API}/v1/whatif/custom", json={}, headers={"Authorization": f"Bearer {v['token']}"})
    checks["viewer_blocked"] = (vw.status_code == 403, f"HTTP {vw.status_code}")
    bad = requests.get(f"{API}/v1/overview", headers={"Authorization": "Bearer cws_nope"})
    checks["bad_session"] = (bad.status_code == 401, f"HTTP {bad.status_code}")
    ok = True
    print(f"fleet ready in {ready:.1f}s")
    for k, (passed, info) in checks.items():
        ok &= bool(passed)
        print(f"{'PASS' if passed else 'FAIL'} {k}: {info}")
    if not a.keep:
        tok = s.post(f"{API}/v1/tenant/delete-request").json()["confirmation_token"]
        print("deleted", s.delete(f"{API}/v1/tenant", params={"confirm": tok}).json())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
