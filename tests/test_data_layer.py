"""Stage 1 data-layer tests (integration: need the Postgres from docker-compose; auto-skipped if unreachable).

- migrations are recorded in schema_migrations and are idempotent
- `metrics` is partitioned by day: rows route to their day partition, unknown days go to metrics_default
- maintenance: hourly roll-up of finished days (min/avg/p95/max), retention only after roll-up
- fixed-seed regression: a deterministic 40-VM / 14-day fleet produces the checked-in analysis snapshot

Run:  docker compose up -d postgres redis && python -m pytest -q tests
"""
from __future__ import annotations

import json
import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "services" / "simulator", ROOT / "services" / "worker"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from db.maintenance import drop_old_partitions, ensure_metrics_partitions, rollup_dirty, rollup_finished_days  # noqa: E402
from db.migrate import run_migrations  # noqa: E402

import simulator as sim          # noqa: E402
import analysis as A             # noqa: E402

pytestmark = pytest.mark.integration

SNAPSHOT_FILE = ROOT / "tests" / "fixtures" / "analysis_snapshot.json"


def _copy(conn, sql, lines):
    with conn.cursor() as cur:
        with cur.copy(sql) as cp:
            cp.write("\n".join(lines) + "\n")


def _tenant(conn, name: str) -> int:
    row = conn.execute(
        "INSERT INTO tenants(name, api_key_hash) VALUES (%s, %s) "
        "ON CONFLICT (name) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash RETURNING id",
        (name, "test-hash-" + name),
    ).fetchone()
    return row[0]


# --------------------------------------------------------------------------- migrations

def test_migrations_recorded_and_idempotent(test_db_url):
    with psycopg.connect(test_db_url) as c:
        versions = [r[0] for r in c.execute("SELECT version FROM schema_migrations ORDER BY 1").fetchall()]
    assert versions == ["0001_init", "0002_metrics_partitioned", "0003_metrics_hourly", "0004_stage2_model_whatif", "0005_stage3_4_operations",
                        "0006_job_ids_rollup_dirty", "0007_web_app", "0008_security"]
    assert run_migrations(test_db_url) == []          # second call applies nothing


def test_metrics_is_range_partitioned_with_default(test_db_url):
    with psycopg.connect(test_db_url) as c:
        relkind = c.execute("SELECT relkind FROM pg_class WHERE relname = 'metrics'").fetchone()[0]
        parts = [r[0] for r in c.execute(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = 'metrics'::regclass").fetchall()]
    assert relkind == "p"                              # partitioned table
    assert "metrics_default" in parts


# --------------------------------------------------------------------------- partitioning / routing

def test_rows_route_to_day_partitions_and_unknown_days_to_default(test_db_url):
    with psycopg.connect(test_db_url) as c:
        tid = _tenant(c, "route-test")
        ensure_metrics_partitions(c, date(2031, 1, 1), date(2031, 1, 2))
        rows = [
            (tid, "route-vm", datetime(2031, 1, 1, 10, 0, tzinfo=timezone.utc), 10.0, 11.0),
            (tid, "route-vm", datetime(2031, 1, 1, 10, 5, tzinfo=timezone.utc), 12.0, 13.0),
            (tid, "route-vm", datetime(2031, 1, 2, 0, 0, tzinfo=timezone.utc), 14.0, 15.0),
            (tid, "route-vm", datetime(2031, 1, 5, 0, 0, tzinfo=timezone.utc), 16.0, 17.0),   # no partition -> default
        ]
        c.cursor().executemany(
            "INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", rows)
        # idempotent retry: duplicates are ignored by the primary key
        c.execute(
            "INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            rows[0],
        )
        n1 = c.execute("SELECT count(*) FROM metrics_20310101 WHERE vm_id = 'route-vm'").fetchone()[0]
        n2 = c.execute("SELECT count(*) FROM metrics_20310102 WHERE vm_id = 'route-vm'").fetchone()[0]
        nd = c.execute("SELECT count(*) FROM metrics_default WHERE vm_id = 'route-vm'").fetchone()[0]
        centre = c.execute("SELECT count(*) FROM metrics WHERE vm_id = 'route-vm'").fetchone()[0]
    assert (n1, n2, nd, centre) == (2, 1, 1, 4)


# --------------------------------------------------------------------------- maintenance: roll-up + retention

def test_rollup_and_retention_only_after_rollup(test_db_url):
    now = datetime(2031, 2, 10, 12, 0, tzinfo=timezone.utc)
    with psycopg.connect(test_db_url) as c:
        tid = _tenant(c, "maint-test")
        ensure_metrics_partitions(c, date(2031, 2, 1), date(2031, 2, 10))
        rows = [
            # Feb 8, one hour, 4 samples: cpu 10,20,30,40  mem 1,2,3,4
            (tid, "maint-vm", datetime(2031, 2, 8, 10, 0, tzinfo=timezone.utc), 10.0, 1.0),
            (tid, "maint-vm", datetime(2031, 2, 8, 10, 15, tzinfo=timezone.utc), 20.0, 2.0),
            (tid, "maint-vm", datetime(2031, 2, 8, 10, 30, tzinfo=timezone.utc), 30.0, 3.0),
            (tid, "maint-vm", datetime(2031, 2, 8, 10, 45, tzinfo=timezone.utc), 40.0, 4.0),
            # Feb 5: old day with a single sample
            (tid, "maint-vm", datetime(2031, 2, 5, 9, 0, tzinfo=timezone.utc), 5.0, 6.0),
            # Feb 10: today (per the fake `now`) - must NOT be rolled up
            (tid, "maint-vm", datetime(2031, 2, 10, 9, 0, tzinfo=timezone.utc), 50.0, 60.0),
        ]
        c.cursor().executemany(
            "INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", rows)

        # retention before any roll-up: nothing may be dropped
        assert drop_old_partitions(c, retention_days=1, now=now) == []
        assert c.execute("SELECT to_regclass('metrics_20310205')").fetchone()[0] is not None

        rolled = rollup_finished_days(c, now=now)
        assert "2031-02-05" in rolled and "2031-02-08" in rolled and "2031-02-10" not in rolled

        r = c.execute(
            "SELECT n, min_cpu, avg_cpu, p95_cpu, max_cpu, min_mem, avg_mem, p95_mem, max_mem "
            "FROM metrics_hourly WHERE tenant_id=%s AND vm_id='maint-vm' "
            "AND hour = '2031-02-08 10:00:00+00'", (tid,)).fetchone()
        assert r[0] == 4
        assert r[1] == pytest.approx(10.0) and r[2] == pytest.approx(25.0)
        assert r[3] == pytest.approx(38.5) and r[4] == pytest.approx(40.0)   # p95 of [10,20,30,40]
        assert r[5] == pytest.approx(1.0) and r[6] == pytest.approx(2.5)
        assert r[7] == pytest.approx(3.85) and r[8] == pytest.approx(4.0)
        # today's sample was not rolled up
        assert c.execute(
            "SELECT count(*) FROM metrics_hourly WHERE tenant_id=%s AND hour = '2031-02-10 09:00:00+00'",
            (tid,)).fetchone()[0] == 0

        # retention after roll-up: Feb 5 and Feb 8 (< Feb 9) are dropped; Feb 10 stays
        dropped = drop_old_partitions(c, retention_days=1, now=now)
        assert "metrics_20310208" in dropped and "metrics_20310205" in dropped
        assert c.execute("SELECT to_regclass('metrics_20310208')").fetchone()[0] is None
        assert c.execute("SELECT to_regclass('metrics_20310210')").fetchone()[0] is not None
        # roll-up rows survive the raw-partition drop
        assert c.execute(
            "SELECT count(*) FROM metrics_hourly WHERE tenant_id=%s AND vm_id='maint-vm'", (tid,)).fetchone()[0] >= 2


# --------------------------------------------------------------------------- fixed-seed regression snapshot

FIXED_NOW = datetime(2026, 12, 20, 12, 30, tzinfo=timezone.utc)
FIXED_SEED = 1000
FIXED_N_VMS = 40
FIXED_RNG_SEED = 1
FIXED_STEPS = 4032            # 14 days at 5-minute steps


def _fixed_seed_snapshot(test_db_url: str) -> dict:
    fleet = sim.make_fleet(FIXED_N_VMS, FIXED_SEED)
    rnd = random.Random(FIXED_RNG_SEED)
    with psycopg.connect(test_db_url) as c:
        tid = _tenant(c, f"regress-{FIXED_SEED}")
        c.execute("DELETE FROM metrics WHERE tenant_id = %s", (tid,))
        c.execute("DELETE FROM vms WHERE tenant_id = %s", (tid,))
        _copy(c, "COPY vms (tenant_id, vm_id, instance_type, env, owner) FROM STDIN",
              [f"{tid}\t{v['vm_id']}\t{v['instance_type']}\t{v['env']}\t{v['owner']}" for v in fleet])
        ensure_metrics_partitions(c, (FIXED_NOW - timedelta(days=14)).date(), FIXED_NOW.date())
        lines = []
        # 14 days at 5-minute steps ending exactly at FIXED_NOW (span = 14.0 days, so the >= 14-day rules apply)
        for i in range(FIXED_STEPS, -1, -1):
            ts = FIXED_NOW - timedelta(minutes=5 * i)
            iso = ts.isoformat()
            for vm in fleet:
                cpu, mem = sim.sample(vm, ts, rnd)
                lines.append(f"{tid}\t{vm['vm_id']}\t{iso}\t{cpu}\t{mem}")
        _copy(c, "COPY metrics (tenant_id, vm_id, ts, cpu_pct, mem_pct) FROM STDIN", lines)
        c.commit()

    import worker as W                                   # needs pandas + redis installed on the host
    cfg = A.default_cfg()
    with psycopg.connect(test_db_url, row_factory=dict_row) as c:
        cat = W.load_catalog(c)
        stats = W.load_stats(c, tid)
    stats["classification"] = A.classify(stats, cfg)
    plans = {"S1": A.plan_s1(stats, cat, cfg), "S2": A.plan_s2(stats, cat, cfg), "S3": A.plan_s3(stats, cat, cfg)}
    snapshot = {
        "vms": int(len(stats)),
        "classifications": {k: int(v) for k, v in stats.classification.value_counts().items()},
        "strategies": {
            s: {"recommendations": int(len(p)), "monthly_saving": round(float(p.saving.sum()), 2) if len(p) else 0.0}
            for s, p in plans.items()
        },
    }
    return snapshot


def test_fixed_seed_analysis_regression(test_db_url):
    snapshot = _fixed_seed_snapshot(test_db_url)
    assert SNAPSHOT_FILE.exists(), f"missing golden snapshot {SNAPSHOT_FILE}: actual={json.dumps(snapshot, sort_keys=True)}"
    golden = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
    assert snapshot == golden


@pytest.mark.integration
def test_backfilled_day_is_rolled_up_via_dirty_pairs(test_db_url):
    """A day already marked rolled-up still gets back-filled samples aggregated through metrics_rollup_dirty."""
    day = date(2026, 3, 3)
    start = datetime(2026, 3, 3, tzinfo=timezone.utc)
    with psycopg.connect(test_db_url) as c:
        ensure_metrics_partitions(c, day, day)
        tid = c.execute("INSERT INTO tenants(name, api_key_hash) VALUES ('dirty-t', 'x-dirty') RETURNING id").fetchone()[0]
        c.execute("INSERT INTO metrics_rollup_days(day) VALUES (%s) ON CONFLICT DO NOTHING", (day,))
        c.execute("INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,'vm-d',%s,10,20),(%s,'vm-d',%s,30,40)",
                  (tid, start, tid, start + timedelta(minutes=5)))
        assert rollup_finished_days(c, now=start + timedelta(days=2)) == []       # global marker skips the day
        c.execute("INSERT INTO metrics_rollup_dirty(tenant_id, day) VALUES (%s, %s)", (tid, day))
        assert rollup_dirty(c, now=start + timedelta(days=2)) == 1
        n, avg = c.execute("SELECT n, avg_cpu FROM metrics_hourly WHERE tenant_id=%s AND vm_id='vm-d'", (tid,)).fetchone()
        assert n == 2 and abs(avg - 20.0) < 1e-6
        assert c.execute("SELECT count(*) FROM metrics_rollup_dirty WHERE tenant_id=%s", (tid,)).fetchone()[0] == 0
        c.rollback()
