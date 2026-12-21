"""Data-retention maintenance for the metrics table.

- ensure_metrics_partitions: daily RANGE partitions metrics_YYYYMMDD (UTC days).
- rollup_finished_days: aggregate raw rows of finished UTC days into metrics_hourly (min/avg/p95/max for cpu and mem);
  idempotent per day via metrics_rollup_days.
- drop_old_partitions: detach + drop raw day partitions older than the retention window, but only for days whose
  roll-up is recorded (never lose un-rolled-up raw data).

Used by the worker (daily, serialised by a Redis lock) and by scripts/seed_db.py / tests (explicit day ranges).
Works with any psycopg connection row factory (uses its own tuple_row cursors).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from psycopg.rows import tuple_row

RAW_RETENTION_DAYS = 30          # keep raw samples this long (default; env RAW_RETENTION_DAYS overrides in worker)
ROLLUP_RETENTION_DAYS = 396      # hourly roll-ups kept 13 months (Assignment 2 sec. 2.2)
PARTITION_AHEAD_DAYS = 3         # create partitions up to today + 3 days

ROLLUP_DAY_SQL = """
INSERT INTO metrics_hourly
       (tenant_id, vm_id, hour, n, min_cpu, avg_cpu, p95_cpu, max_cpu, min_mem, avg_mem, p95_mem, max_mem)
SELECT tenant_id, vm_id,
       date_trunc('hour', ts AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS hour,
       count(*),
       min(cpu_pct), avg(cpu_pct),
       percentile_cont(0.95) WITHIN GROUP (ORDER BY cpu_pct), max(cpu_pct),
       min(mem_pct), avg(mem_pct),
       percentile_cont(0.95) WITHIN GROUP (ORDER BY mem_pct), max(mem_pct)
FROM metrics
WHERE ts >= %(s)s AND ts < %(e)s
GROUP BY 1, 2, 3
ON CONFLICT (tenant_id, vm_id, hour) DO UPDATE SET
  n = EXCLUDED.n,
  min_cpu = EXCLUDED.min_cpu, avg_cpu = EXCLUDED.avg_cpu, p95_cpu = EXCLUDED.p95_cpu, max_cpu = EXCLUDED.max_cpu,
  min_mem = EXCLUDED.min_mem, avg_mem = EXCLUDED.avg_mem, p95_mem = EXCLUDED.p95_mem, max_mem = EXCLUDED.max_mem
"""


def ensure_metrics_partitions(conn, start_day: date, end_day: date) -> list[str]:
    """Create daily partitions metrics_YYYYMMDD for every UTC day in [start_day, end_day]. Returns names created."""
    created: list[str] = []
    with conn.cursor(row_factory=tuple_row) as cur:
        day = start_day
        while day <= end_day:
            name = f"metrics_{day.strftime('%Y%m%d')}"
            cur.execute("SELECT to_regclass(%s)", (name,))
            if cur.fetchone()[0] is None:
                start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
                end = start + timedelta(days=1)
                cur.execute(
                    f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF metrics "
                    f"FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"
                )
                created.append(name)
            day += timedelta(days=1)
    return created


def rollup_finished_days(conn, now: datetime | None = None) -> list[str]:
    """Aggregate raw rows of finished UTC days (not yet rolled up) into metrics_hourly. Returns days rolled up."""
    now = now or datetime.now(timezone.utc)
    today_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(
            "SELECT DISTINCT (ts AT TIME ZONE 'UTC')::date AS d FROM metrics WHERE ts < %s",
            (today_start,),
        )
        present = [r[0] for r in cur.fetchall()]
        if not present:
            return []
        cur.execute("SELECT day FROM metrics_rollup_days WHERE day = ANY(%s)", (present,))
        done = {r[0] for r in cur.fetchall()}
    todo = sorted(d for d in present if d not in done)
    for d in todo:
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        conn.execute(ROLLUP_DAY_SQL, {"s": start, "e": end})
        conn.execute("INSERT INTO metrics_rollup_days(day) VALUES (%s) ON CONFLICT DO NOTHING", (d,))
    return [d.isoformat() for d in todo]


def rollup_tenant_day(conn, tenant_ids: list[int], d: date) -> None:
    """Re-roll one UTC day for the given tenants only (idempotent upsert)."""
    start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    sql = ROLLUP_DAY_SQL.replace("WHERE ts >= %(s)s AND ts < %(e)s", "WHERE ts >= %(s)s AND ts < %(e)s AND tenant_id = ANY(%(t)s)")
    conn.execute(sql, {"s": start, "e": start + timedelta(days=1), "t": list(tenant_ids)})


def rollup_dirty(conn, now: datetime | None = None, limit: int = 200) -> int:
    """Roll up (tenant, finished day) pairs recorded by ingest for late/back-filled samples. Returns pairs done."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT tenant_id, day FROM metrics_rollup_dirty WHERE day < %s ORDER BY day LIMIT %s",
                    (now.date(), limit))
        pairs = cur.fetchall()
    for tenant_id, d in pairs:
        rollup_tenant_day(conn, [tenant_id], d)
        conn.execute("DELETE FROM metrics_rollup_dirty WHERE tenant_id = %s AND day = %s", (tenant_id, d))
    return len(pairs)


def drop_old_partitions(conn, retention_days: int = RAW_RETENTION_DAYS, now: datetime | None = None,
                        archive=None) -> list[str]:
    """Detach and drop raw day partitions older than retention_days, only for days whose roll-up is recorded."""
    now = now or datetime.now(timezone.utc)
    cutoff = now.date() - timedelta(days=retention_days)
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname ~ '^metrics_[0-9]{8}$'"
        )
        names = [r[0] for r in cur.fetchall()]
    dropped: list[str] = []
    for name in sorted(names):
        try:
            day = datetime.strptime(name[len("metrics_"):], "%Y%m%d").date()
        except ValueError:
            continue
        if day >= cutoff:
            continue
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute("SELECT 1 FROM metrics_rollup_days WHERE day = %s", (day,))
            if cur.fetchone() is None:
                continue                       # never drop raw data that has not been rolled up yet
        if archive:
            archive(conn, day)             # raises on failure, so the raw data is never dropped unarchived
        conn.execute(f"ALTER TABLE metrics DETACH PARTITION {name}")
        conn.execute(f"DROP TABLE {name}")
        dropped.append(name)
    return dropped


def run_maintenance(conn, retention_days: int = RAW_RETENTION_DAYS, now: datetime | None = None, archive=None) -> dict:
    """One maintenance pass: ensure partitions around today, roll up finished days, drop expired raw partitions."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    created = ensure_metrics_partitions(
        conn, today - timedelta(days=retention_days), today + timedelta(days=PARTITION_AHEAD_DAYS)
    )
    rolled = rollup_finished_days(conn, now=now)
    rollup_dirty(conn, now=now, limit=100000)
    dropped = drop_old_partitions(conn, retention_days=retention_days, now=now, archive=archive)
    conn.execute("DELETE FROM metrics_hourly WHERE hour < %s", (now - timedelta(days=ROLLUP_RETENTION_DAYS),))
    return {"created_partitions": created, "rolled_days": rolled, "dropped_partitions": dropped}
