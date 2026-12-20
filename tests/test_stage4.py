"""Stage 4 tests: billing boundaries, role gating, reliable queue reaping, and PostgreSQL RLS isolation."""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from economics import billing  # noqa: E402
from libs import queue as Q  # noqa: E402
from libs.roles import can  # noqa: E402
from libs.security import hash_password, verify_password  # noqa: E402


# --------------------------------------------------------------------------- billing boundaries

def test_billing_plan_selection_boundaries():
    assert billing.plan_for_vms(0) == "community"
    assert billing.plan_for_vms(5) == "community"
    assert billing.plan_for_vms(6) == "starter"
    assert billing.plan_for_vms(25) == "starter"
    assert billing.plan_for_vms(26) == "growth"
    assert billing.plan_for_vms(100) == "growth"
    assert billing.plan_for_vms(101) == "enterprise"


def test_billing_invoice_boundaries():
    inv = billing.invoice("community", 5, 5).as_dict()
    assert inv["total_usd"] == 0.0 and inv["extra_runs"] == 0
    inv = billing.invoice("community", 5, 6).as_dict()
    assert inv["extra_runs"] == 1 and inv["total_usd"] == 0.50

    inv = billing.invoice("starter", 25, 20).as_dict()
    assert inv["total_usd"] == 59.0
    inv = billing.invoice("starter", 25, 21).as_dict()
    assert inv["total_usd"] == 59.50

    inv = billing.invoice("growth", 26, 30).as_dict()
    assert inv["total_usd"] == 65.0            # 26 * 2.50
    inv = billing.invoice("growth", 100, 31).as_dict()
    assert inv["total_usd"] == 250.50         # 100 * 2.50 + 1 extra run

    inv = billing.invoice("enterprise", 101, 50).as_dict()
    assert inv["total_usd"] == 202.0          # 101 * 2.00
    inv = billing.invoice("enterprise", 150, 52).as_dict()
    assert inv["total_usd"] == 301.0          # 300 + 2 * 0.50
    with pytest.raises(ValueError):
        billing.invoice("gold", 1, 0)


# --------------------------------------------------------------------------- roles and passwords

def test_role_gating():
    assert can("viewer", "view") and not can("viewer", "whatif") and not can("viewer", "export") and not can("viewer", "billing")
    assert can("analyst", "whatif") and can("analyst", "export") and not can("analyst", "billing")
    assert can("admin", "whatif") and can("admin", "export") and can("admin", "billing")
    assert can("billing", "billing") and can("billing", "view") and not can("billing", "whatif")
    assert not can(None, "view") and not can("bogus", "view")


def test_password_hash_and_verify():
    h = hash_password("correct horse battery staple")
    assert h.startswith("pbkdf2_sha256$")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    assert hash_password("x") != hash_password("x")          # random salt


# --------------------------------------------------------------------------- queue (Redis db 15)

def _redis():
    import redis
    port = os.environ.get("REDIS_PORT", "6379")
    r = redis.Redis(host="127.0.0.1", port=int(port), db=15, decode_responses=True, socket_timeout=2)
    try:
        r.ping()
    except Exception as e:
        pytest.skip(f"Redis not reachable on 127.0.0.1:{port}: {e}")
    return r


@pytest.mark.integration
def test_reliable_queue_fifo_reap_and_dead_letter():
    rds = _redis()
    rds.flushdb()
    w1 = "test-w1-" + uuid.uuid4().hex[:6]
    w2 = "test-w2-" + uuid.uuid4().hex[:6]
    Q.touch_heartbeat(rds, w1, 30)
    Q.enqueue(rds, {"kind": "analyze", "tenant_id": 1, "tag": "first"})
    Q.enqueue(rds, {"kind": "analyze", "tenant_id": 1, "tag": "second"})
    raw1 = Q.claim(rds, w1, timeout=1)
    assert json.loads(raw1)["tag"] == "first" and rds.llen(Q.processing_list(w1)) == 1
    # alive worker is not reaped
    assert Q.reap_orphans(rds)["requeued"] == 0
    Q.ack(rds, w1, raw1)
    assert rds.llen(Q.processing_list(w1)) == 0

    # dead worker: claim without heartbeat, reaper moves the orphan back to jobs with attempts=1
    raw2 = Q.claim(rds, w2, timeout=1)
    assert json.loads(raw2)["tag"] == "second"
    rds.delete(Q.heartbeat_key(w2))
    res = Q.reap_orphans(rds)
    assert res["requeued"] == 1 and res["dead"] == 0
    assert rds.llen(Q.JOBS) == 1 and rds.llen(Q.processing_list(w2)) == 0

    # two more failures -> dead-letter after 3 total attempts
    w3 = "test-w3-" + uuid.uuid4().hex[:6]
    Q.touch_heartbeat(rds, w3, 30)
    raw3 = Q.claim(rds, w3, timeout=1)
    job = json.loads(raw3)
    assert job["attempts"] == 1 and job["tag"] == "second"
    assert Q.requeue_or_dead(rds, raw3, "boom") is False
    raw4 = Q.claim(rds, w3, timeout=1)
    assert json.loads(raw4)["attempts"] == 2
    assert Q.requeue_or_dead(rds, raw4, "boom again") is True
    assert rds.llen(Q.DEAD) == 1
    dead_job = json.loads(rds.lindex(Q.DEAD, 0))
    assert dead_job["attempts"] == 3 and dead_job["error"] == "boom again"
    rds.flushdb()


# --------------------------------------------------------------------------- RLS isolation

def _app_url(dbname):
    user = os.environ.get("POSTGRES_USER", "cloudwaste")
    pw = os.environ["CW_APP_PASSWORD"]
    port = os.environ.get("POSTGRES_PORT", "5432")
    return f"postgresql://cw_app:{pw}@127.0.0.1:{port}/{dbname}"


@pytest.mark.integration
def test_rls_tenant_isolation(test_db_url):
    import psycopg
    from tests.conftest import TEST_DB_NAME
    app_url = _app_url(TEST_DB_NAME)
    suffix = uuid.uuid4().hex[:8]
    with psycopg.connect(test_db_url) as admin:
        a = admin.execute(
            "INSERT INTO tenants(name, api_key_hash, plan, timezone) VALUES (%s,%s,'growth','UTC') RETURNING id",
            (f"rls-a-{suffix}", f"hash-a-{suffix}")).fetchone()[0]
        b = admin.execute(
            "INSERT INTO tenants(name, api_key_hash, plan, timezone) VALUES (%s,%s,'growth','UTC') RETURNING id",
            (f"rls-b-{suffix}", f"hash-b-{suffix}")).fetchone()[0]
        for tid in (a, b):
            admin.execute("INSERT INTO vms(tenant_id, vm_id, instance_type, env) VALUES (%s,%s,'m5.large','production')",
                          (tid, f"vm-{tid}"))
            admin.execute(
                "INSERT INTO findings(tenant_id, vm_id, classification, monthly_cost) VALUES (%s,%s,'idle',70.08)",
                (tid, f"vm-{tid}"))
            admin.execute(
                "INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,%s,%s,1,1)",
                (tid, f"vm-{tid}", datetime(2042, 1, 1, 0, 0, tzinfo=timezone.utc)))
        admin.commit()

    with psycopg.connect(app_url) as app:
        with app.transaction():
            app.execute("SELECT set_config('app.tenant_id', %s, true)", (str(a),))
            assert app.execute("SELECT count(*) FROM vms").fetchone()[0] == 1
            assert app.execute("SELECT count(*) FROM findings").fetchone()[0] == 1
            assert app.execute("SELECT count(*) FROM metrics WHERE tenant_id=%s", (a,)).fetchone()[0] == 1
            assert app.execute("SELECT count(*) FROM metrics").fetchone()[0] == 1
            assert app.execute("SELECT count(*) FROM metrics WHERE tenant_id=%s", (b,)).fetchone()[0] == 0
            assert [r[0] for r in app.execute("SELECT id FROM tenants ORDER BY id").fetchall()] == [a]
        # cross-tenant insert is blocked by RLS WITH CHECK
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with app.transaction():
                app.execute("SELECT set_config('app.tenant_id', %s, true)", (str(a),))
                app.execute(
                    "INSERT INTO findings(tenant_id, vm_id, classification, monthly_cost) VALUES (%s,%s,'idle',1)",
                    (b, f"vm-{b}"))
        # no tenant context -> no rows
        with app.transaction():
            assert app.execute("SELECT count(*) FROM findings").fetchone()[0] == 0
        # direct child-partition access is denied for cw_app (only the parent is granted, with RLS)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with app.transaction():
                app.execute("SELECT set_config('app.tenant_id', %s, true)", (str(a),))
                app.execute("SELECT count(*) FROM metrics_default")

    with psycopg.connect(test_db_url) as admin:
        assert admin.execute("SELECT count(*) FROM findings WHERE tenant_id = ANY(%s)", ([a, b],)).fetchone()[0] == 2
        admin.execute("DELETE FROM tenants WHERE id = ANY(%s)", ([a, b],))
        admin.commit()
