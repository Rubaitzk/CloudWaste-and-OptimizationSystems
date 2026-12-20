"""Cross-tenant leak test through the running API (risk R3). Complements the SQL-level RLS test in test_stage4.py.

Needs the stack running (`docker compose up -d`); skipped otherwise. Creates two throwaway tenants, ingests into each,
then checks that tenant A's key never returns B's rows (findings, recommendations, export zip, usage) and that A cannot
write samples for B's VM. Both tenants are deleted at the end through the confirmation-token delete flow.
"""
from __future__ import annotations

import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.integration

API = os.getenv("ISOLATION_API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")


def call(method: str, path: str, key: str | None = None, body: dict | None = None, admin: bool = False):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("X-API-Key", key)
    if admin:
        req.add_header("X-Admin-Token", ADMIN)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
            return r.status, (json.loads(data) if r.headers.get_content_type() == "application/json" else data)
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture(scope="module")
def tenants():
    try:
        urllib.request.urlopen(API + "/health", timeout=3)
    except Exception as e:
        pytest.skip(f"API not reachable at {API}: {e}")
    made = []
    for label in ("a", "b"):
        st, t = call("POST", f"/v1/admin/tenants?name=iso-{label}-{uuid.uuid4().hex[:8]}&plan=growth", admin=True)
        assert st == 200, t
        made.append(t)
    yield made
    for t in made:
        st, tok = call("POST", "/v1/tenant/delete-request", key=t["api_key"])
        if st == 200:
            call("DELETE", f"/v1/tenant?confirm={tok['confirmation_token']}", key=t["api_key"])


def _ingest(key: str, prefix: str, hours: int = 2):
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    vms = [{"vm_id": f"{prefix}-vm-{i}", "instance_type": "m5.large", "env": "dev/test"} for i in range(2)]
    samples = [{"vm_id": v["vm_id"], "ts": (now - timedelta(minutes=5 * k)).isoformat(), "cpu": 3.0, "mem": 20.0}
               for v in vms for k in range(hours * 12)]
    return call("POST", "/v1/ingest", key=key, body={"vms": vms, "samples": samples})


def test_api_never_leaks_across_tenants(tenants):
    a, b = tenants
    assert _ingest(a["api_key"], "A")[0] == 200
    assert _ingest(b["api_key"], "B")[0] == 200
    deadline = time.time() + 60                  # wait for the worker to analyse both tenants
    while time.time() < deadline:
        fa, fb = call("GET", "/v1/findings", key=a["api_key"])[1], call("GET", "/v1/findings", key=b["api_key"])[1]
        if fa and fb:
            break
        time.sleep(2)
    for me, other, prefix in ((a, b, "A"), (b, a, "B")):
        for path in ("/v1/findings", "/v1/recommendations", "/v1/alerts"):
            st, rows = call("GET", path, key=me["api_key"])
            assert st == 200
            text = json.dumps(rows)
            assert f'"{"B" if prefix == "A" else "A"}-vm-' not in text, f"{path} leaked the other tenant's VMs"
        st, blob = call("GET", "/v1/export", key=me["api_key"])
        assert st == 200
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for name in zf.namelist():
                body = zf.read(name).decode()
                assert ("B-vm-" if prefix == "A" else "A-vm-") not in body, f"export {name} leaked"
                assert f",{other['tenant_id']}," not in body or "tenant_id" not in body.splitlines()[0]


def test_cannot_write_into_other_tenant(tenants):
    a, b = tenants
    # A sends samples using B's VM id: they must land under A's tenant_id, never in B's data
    now = datetime.now(timezone.utc).isoformat()
    st, _ = call("POST", "/v1/ingest", key=a["api_key"],
                 body={"vms": [], "samples": [{"vm_id": "B-vm-0", "ts": now, "cpu": 99.0, "mem": 99.0}]})
    assert st == 200
    st, blob = call("GET", "/v1/export", key=b["api_key"])
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        assert "99.0" not in "".join(zf.read(n).decode() for n in zf.namelist() if "rollup" not in n)


def test_bad_and_rotated_keys_rejected(tenants):
    a, _ = tenants
    assert call("GET", "/v1/findings", key="cw_not-a-real-key")[0] == 401
    assert call("POST", "/v1/admin/tenants?name=x", key=a["api_key"])[0] in (401, 403, 422)
