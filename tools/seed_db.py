"""Bulk loader: generate fleets with the simulator's generator and COPY them straight into Postgres.

Usage:
    python tools/seed_db.py --vms 1500 --tenants 1 --days 14 --seed 1
    python tools/seed_db.py --vms 350  --days 14 --seed 2

- Connects to the running Postgres through its localhost-only published port (POSTGRES_PORT, default 5432) using the
  POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB values from .env (or DATABASE_URL if set).
- Runs the SQL migrations if needed and creates daily `metrics` partitions for the whole history window.
- Inserts tenants + their fleets (same make_fleet() as services/simulator) and the samples via COPY (text format).
- Re-running with the same seed/name replaces that tenant's rows (so a benchmark is reproducible).
- Prints a JSON summary and writes it to results/seed_db_<timestamp>.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import secrets
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv(ROOT / ".env")

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "simulator"))

import psycopg                            # noqa: E402
import simulator as sim                   # noqa: E402
from db.maintenance import ensure_metrics_partitions, rollup_tenant_day   # noqa: E402
from db.migrate import run_migrations     # noqa: E402


def db_url() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    user = os.getenv("POSTGRES_USER", "cloudwaste")
    pw = os.getenv("POSTGRES_PASSWORD", "change-me")
    db = os.getenv("POSTGRES_DB", "cloudwaste")
    port = os.getenv("POSTGRES_PORT", "5432")
    # 127.0.0.1, not localhost: on Windows 'localhost' falls back to ::1 with a ~2 s delay per connection
    return f"postgresql://{user}:{pw}@127.0.0.1:{port}/{db}"


def _copy_lines(cur, sql: str, lines: list[str]) -> None:
    with cur.copy(sql) as cp:
        cp.write("\n".join(lines) + "\n")


COPY_METRICS_SQL = "COPY metrics (tenant_id, vm_id, ts, cpu_pct, mem_pct) FROM STDIN"


def _copy_vm_batch(url: str, tid: int, items: list[tuple[int, dict]], ts_list, ts_iso, seed: int) -> int:
    """Generate samples and COPY them for one batch of VMs on a dedicated connection (runs in a worker process)."""
    rows = 0
    steps = len(ts_list)
    with psycopg.connect(url) as conn:
        with conn.cursor() as cur:
            for idx, vm in items:
                vm_id = vm["vm_id"]
                lines = []
                for i in range(steps):
                    c, m = sim.sample(vm, ts_list[i])
                    lines.append(f"{tid}\t{vm_id}\t{ts_iso[i]}\t{c}\t{m}")
                # rotate the insertion order per VM: spreads concurrent COPYs across the (tenant_id, ts) index pages
                # (the generated rows and the RNG sequence are unchanged)
                off = (idx * 53) % steps
                if off:
                    lines = lines[off:] + lines[:off]
                _copy_lines(cur, COPY_METRICS_SQL, lines)
                rows += steps
        conn.commit()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Bulk-load synthetic fleets + 5-minute samples straight into Postgres via COPY.")
    ap.add_argument("--vms", type=int, default=1500, help="total VMs across all tenants")
    ap.add_argument("--tenants", type=int, default=1)
    ap.add_argument("--days", type=float, default=14.0, help="days of history ending at the aligned 'now'")
    ap.add_argument("--step-min", type=int, default=5, help="minutes between samples (design: 5)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--prefix", default="seed", help="tenant name prefix: <prefix>-<seed>-<tenant index>")
    ap.add_argument("--workers", type=int, default=4, help="parallel COPY connections")
    ap.add_argument("--no-migrate", action="store_true", help="skip the migration check")
    ap.add_argument("--rollup-now", action="store_true", help="build hourly roll-ups inline (else queue them for the worker)")
    a = ap.parse_args()

    url = db_url()
    t0 = time.time()
    if not a.no_migrate:
        run_migrations(url)

    per = max(1, a.vms // a.tenants)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % a.step_min)
    steps = int(a.days * 24 * 60 / a.step_min)
    ts_list = [now - timedelta(minutes=i * a.step_min) for i in range(steps, 0, -1)]
    ts_iso = [t.isoformat() for t in ts_list]

    total_rows = 0
    with psycopg.connect(url) as conn:
        created = ensure_metrics_partitions(conn, ts_list[0].date(), ts_list[-1].date())
        conn.commit()

        tenants = []
        for t in range(a.tenants):
            name = f"{a.prefix}-{a.seed}-{t}"
            key_hash = hashlib.sha256(secrets.token_urlsafe(24).encode()).hexdigest()
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO tenants(name, api_key_hash) VALUES (%s, %s) "
                    "ON CONFLICT (name) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash RETURNING id",
                    (name, key_hash),
                )
                tid = cur.fetchone()[0]
                # re-runnable: replace this tenant's existing raw data and inventory
                cur.execute("DELETE FROM metrics WHERE tenant_id = %s", (tid,))
                cur.execute("DELETE FROM vm_model WHERE tenant_id = %s", (tid,))
                cur.execute("DELETE FROM vms WHERE tenant_id = %s", (tid,))
            fleet = sim.make_fleet(per, a.seed * 1000 + t)
            with conn.cursor() as cur:
                _copy_lines(cur, "COPY vms (tenant_id, vm_id, instance_type, env, owner) FROM STDIN",
                            [f"{tid}\t{v['vm_id']}\t{v['instance_type']}\t{v['env']}\t{v['owner']}" for v in fleet])
                _copy_lines(
                    cur,
                    "COPY vm_model (tenant_id, vm_id, seed, profile, need_cpu, need_mem, phase) FROM STDIN",
                    [f"{tid}\t{v['vm_id']}\t{v['seed']}\t{v['profile']}\t{v['need_cpu']}\t{v['need_mem']}\t{v['phase']}" for v in fleet],
                )
            conn.commit()
            tenants.append((tid, fleet))

        t_gen0 = time.time()
        tasks = [(tid, idx, vm) for tid, fleet in tenants for idx, vm in enumerate(fleet)]
        n_workers = max(1, min(a.workers, len(tasks)))
        batches: list[list[tuple[int, dict]]] = [[] for _ in range(n_workers)]
        for k, (tid, idx, vm) in enumerate(tasks):
            batches[k % n_workers].append((tid, idx, vm))
        with ProcessPoolExecutor(max_workers=n_workers) as pool:
            futures = []
            for batch in batches:
                if not batch:
                    continue
                # group a batch's items by tenant so each copy call gets a consistent tid
                by_tenant: dict[int, list[tuple[int, dict]]] = {}
                for tid, idx, vm in batch:
                    by_tenant.setdefault(tid, []).append((idx, vm))
                for tid, items in by_tenant.items():
                    futures.append(pool.submit(_copy_vm_batch, url, tid, items, ts_list, ts_iso, a.seed))
            total_rows = sum(f.result() for f in futures)
        t_gen1 = time.time()

        # hourly roll-ups for the loaded finished days: either now (timed) or queued for the worker
        days = sorted({t.date() for t in ts_list if t.date() < datetime.now(timezone.utc).date()})
        tids = [tid for tid, _ in tenants]
        t_roll0 = time.time()
        with conn.cursor() as cur:
            for d in days:
                if a.rollup_now:
                    rollup_tenant_day(conn, tids, d)
                else:
                    cur.executemany("INSERT INTO metrics_rollup_dirty(tenant_id, day) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                                    [(tid, d) for tid in tids])
        conn.commit()
        t_roll1 = time.time()

        with conn.cursor() as cur:
            # the partitioned parent has no storage of its own: sum the leaf partitions
            cur.execute(
                "WITH parts AS (SELECT inhrelid FROM pg_inherits WHERE inhparent = 'metrics'::regclass) "
                "SELECT (SELECT count(*) FROM metrics), "
                "       coalesce((SELECT sum(pg_total_relation_size(inhrelid))::bigint FROM parts), 0), "
                "       coalesce((SELECT sum(pg_relation_size(inhrelid))::bigint FROM parts), 0), "
                "       coalesce((SELECT sum(pg_indexes_size(inhrelid))::bigint FROM parts), 0)"
            )
            rows, total_bytes, heap_bytes, index_bytes = cur.fetchone()
            cur.execute("SELECT pg_database_size(current_database())")
            db_bytes = cur.fetchone()[0]

    elapsed = round(time.time() - t0, 2)
    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "vms": per * a.tenants, "tenants": a.tenants, "days": a.days, "step_min": a.step_min, "seed": a.seed,
        "steps_per_vm": steps, "rows_loaded": total_rows, "metrics_rows_total": rows,
        "created_partitions": created,
        "seconds_total": elapsed,
        "seconds_generate_and_copy": round(t_gen1 - t_gen0, 2),
        "seconds_rollup": round(t_roll1 - t_roll0, 2) if a.rollup_now else None,
        "rows_per_second": round(total_rows / max(elapsed, 1e-6)),
        "metrics_total_bytes": total_bytes, "metrics_heap_bytes": heap_bytes, "metrics_index_bytes": index_bytes,
        "db_size_bytes": db_bytes,
    }
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"seed_db_{datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
    out.write_text(json.dumps(row, indent=2), encoding="utf-8")
    print(json.dumps(row, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
