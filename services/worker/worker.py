"""Analysis worker. Pulls jobs from Redis, aggregates in SQL, applies analysis.py, writes results back.
Stateless: scale with `docker compose up --scale worker=N`."""
import json, logging, os, signal, socket, time
from datetime import datetime, timezone
import pandas as pd
import redis
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import analysis as A
from db.maintenance import RAW_RETENTION_DAYS, run_maintenance
from db.migrate import run_migrations

DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
WINDOW_DAYS = int(os.getenv("WINDOW_DAYS", "30"))
RETENTION_DAYS = int(os.getenv("RAW_RETENTION_DAYS", str(RAW_RETENTION_DAYS)))
HOST = socket.gethostname()
logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","worker":"' + HOST + '","msg":"%(message)s"}')
log = logging.getLogger("worker")

STATS_SQL = """
WITH w AS (
  SELECT vm_id, cpu_pct, mem_pct, ts,
         (extract(isodow FROM ts AT TIME ZONE 'UTC') >= 6
          OR extract(hour FROM ts AT TIME ZONE 'UTC') < 8
          OR extract(hour FROM ts AT TIME ZONE 'UTC') >= 20) AS off
  FROM metrics
  WHERE tenant_id = %(t)s
    AND ts >= (SELECT max(ts) FROM metrics WHERE tenant_id = %(t)s) - make_interval(days => %(days)s)
)
SELECT w.vm_id, v.instance_type, v.env, count(*) AS n,
  extract(epoch FROM max(ts) - min(ts)) / 86400.0 AS days,
  avg(cpu_pct) AS avg_cpu,
  percentile_cont(0.95) WITHIN GROUP (ORDER BY cpu_pct) AS p95_cpu,
  percentile_cont(0.99) WITHIN GROUP (ORDER BY cpu_pct) AS p99_cpu,
  max(cpu_pct) AS peak_cpu,
  avg(mem_pct) AS avg_mem,
  percentile_cont(0.95) WITHIN GROUP (ORDER BY mem_pct) AS p95_mem,
  percentile_cont(0.99) WITHIN GROUP (ORDER BY mem_pct) AS p99_mem,
  max(mem_pct) AS peak_mem,
  100.0 * avg(((cpu_pct > 85) OR (mem_pct > 85))::int) AS pct_sat,
  coalesce(avg(cpu_pct) FILTER (WHERE off), 0) AS off_avg,
  coalesce(max(cpu_pct) FILTER (WHERE off), 0) AS off_peak,
  coalesce(100.0 * avg((cpu_pct >= 10)::int) FILTER (WHERE off), 0) AS off_busy_pct
FROM w JOIN vms v ON v.vm_id = w.vm_id AND v.tenant_id = %(t)s
GROUP BY w.vm_id, v.instance_type, v.env
"""

RISK_SQL = """
SELECT m.vm_id, 100.0 * avg(((m.cpu_pct * r.cr > 85) OR (m.mem_pct * r.mr > 85))::int) AS risk
FROM metrics m
JOIN unnest(%(ids)s::text[], %(cr)s::float8[], %(mr)s::float8[]) AS r(vm_id, cr, mr) ON r.vm_id = m.vm_id
WHERE m.tenant_id = %(t)s
  AND m.ts >= (SELECT max(ts) FROM metrics WHERE tenant_id = %(t)s) - make_interval(days => %(days)s)
GROUP BY m.vm_id
"""


def load_catalog(c) -> pd.DataFrame:
    return pd.DataFrame(c.execute("SELECT * FROM price_catalog").fetchall()).set_index("instance_type").astype({"hourly_usd": float})


def load_stats(c, tenant) -> pd.DataFrame:
    rows = c.execute(STATS_SQL, {"t": tenant, "days": WINDOW_DAYS}).fetchall()
    df = pd.DataFrame(rows)
    for col in df.columns.difference(["vm_id", "instance_type", "env"]):
        df[col] = df[col].astype(float)
    return df


def add_risk(c, tenant, plan) -> pd.DataFrame:
    if plan.empty or "risk_pct" in plan:
        return plan
    r = c.execute(RISK_SQL, {"t": tenant, "days": WINDOW_DAYS, "ids": list(plan.vm_id),
                             "cr": list(plan.cpu_ratio), "mr": list(plan.mem_ratio)}).fetchall()
    risk = {x["vm_id"]: float(x["risk"]) for x in r}
    plan = plan.copy()
    plan["risk_pct"] = plan.vm_id.map(risk).fillna(0.0)
    return plan


def run_analysis(pool, tenant) -> int:
    cfg = A.default_cfg()
    with pool.connection() as c:
        cat = load_catalog(c)
        stats = load_stats(c, tenant)
        if stats.empty:
            return 0
        stats["classification"] = A.classify(stats, cfg)
        stats["monthly_cost"] = stats.instance_type.map(lambda t: A.monthly_cost(t, cat))
        plans = {"S1": A.plan_s1(stats, cat, cfg), "S2": A.plan_s2(stats, cat, cfg), "S3": A.plan_s3(stats, cat, cfg)}
        plans = {k: add_risk(c, tenant, p) for k, p in plans.items()}
        with c.transaction():
            c.execute("DELETE FROM findings WHERE tenant_id=%s", (tenant,))
            c.execute("DELETE FROM recommendations WHERE tenant_id=%s", (tenant,))
            c.cursor().executemany(
                "INSERT INTO findings(tenant_id,vm_id,classification,avg_cpu,p95_cpu,peak_cpu,avg_mem,peak_mem,monthly_cost) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(tenant, r.vm_id, r.classification, r.avg_cpu, r.p95_cpu, r.peak_cpu, r.avg_mem, r.peak_mem, r.monthly_cost) for r in stats.itertuples()])
            for s, p in plans.items():
                c.cursor().executemany(
                    "INSERT INTO recommendations(tenant_id,vm_id,strategy,current_type,recommended,monthly_saving,perf_risk_pct) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    [(tenant, r.vm_id, s, r.current_type, r.recommended, round(r.saving, 2), r.risk_pct) for r in p.itertuples()])
    return len(stats)


def run_whatif(pool, tenant, strategy) -> int:
    """FR7 (simplified): apply a strategy to a COPY of the fleet and compare before/after.
    TODO(agent, stage 4): re-run the simulator with the new sizes so 'after' is measured, not calculated."""
    t0 = time.time()
    cfg = A.default_cfg()
    with pool.connection() as c:
        cat = load_catalog(c)
        stats = load_stats(c, tenant)
        if stats.empty:
            return 0
        stats["classification"] = A.classify(stats, cfg)
        plan = {"S1": A.plan_s1, "S2": A.plan_s2, "S3": A.plan_s3}[strategy](stats, cat, cfg)
        plan = add_risk(c, tenant, plan)
        before = sum(A.monthly_cost(t, cat) for t in stats.instance_type)
        after = before - float(plan.saving.sum()) if not plan.empty else before
        cur_vcpu = stats.instance_type.map(cat.vcpu)
        used = (stats.avg_cpu / 100 * cur_vcpu).sum()
        new_vcpu = cur_vcpu.copy()
        if not plan.empty and strategy != "S3":
            newtype = dict(zip(plan.vm_id, plan.recommended))
            new_vcpu = pd.Series([cat.loc[newtype.get(v, t), "vcpu"] for v, t in zip(stats.vm_id, stats.instance_type)], index=stats.index)
        changed = set(plan.vm_id) if not plan.empty else set()
        base_sat = stats.loc[~stats.vm_id.isin(changed), "pct_sat"].sum()
        risk_sum = (plan.risk_pct.sum() if not plan.empty else 0) + base_sat
        ms = int((time.time() - t0) * 1000)
        c.execute("INSERT INTO whatif_runs(tenant_id,strategy,cost_before,cost_after,avg_cpu_before,avg_cpu_after,perf_risk_after_pct,vms_changed,duration_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (tenant, strategy, round(before, 2), round(after, 2), 100 * used / cur_vcpu.sum(), 100 * used / new_vcpu.sum(),
                   risk_sum / len(stats), len(changed), ms))
    return len(stats)


def handle(pool, job):
    kind, tenant = job["kind"], job["tenant_id"]
    t0 = time.time()
    status, note, n = "ok", None, 0
    try:
        n = run_analysis(pool, tenant) if kind == "analyze" else run_whatif(pool, tenant, job["strategy"])
    except Exception as e:
        status, note = "error", str(e)[:300]
        log.error("job failed kind=%s tenant=%s err=%s", kind, tenant, e)
    ms = int((time.time() - t0) * 1000)
    with pool.connection() as c:
        c.execute("INSERT INTO job_log(tenant_id,kind,status,queued_at,finished_at,duration_ms,vms,worker,note) VALUES (%s,%s,%s,to_timestamp(%s),now(),%s,%s,%s,%s)",
                  (tenant, kind, status, job.get("queued_at", time.time()), ms, n, HOST, note))
    log.info("job kind=%s tenant=%s status=%s vms=%s ms=%s", kind, tenant, status, n, ms)


def maybe_maintenance(pool, rds):
    """Daily maintenance (partitions, hourly roll-ups, raw retention), run by one elected worker via a Redis lock.

    Called at startup and on every loop iteration: it does real work at most once per UTC day across all workers.
    """
    today = datetime.now(timezone.utc).date().isoformat()
    if rds.get("maint:last_day") == today:
        return
    if not rds.set("maint:lock", 1, nx=True, ex=900):        # another worker is on it
        return
    try:
        if rds.get("maint:last_day") == today:               # re-check under the lock
            return
        with pool.connection() as c:
            with c.transaction():
                res = run_maintenance(c, retention_days=RETENTION_DAYS)
        rds.set("maint:last_day", today, ex=2 * 86400)
        log.info("maintenance done created_partitions=%s rolled_days=%s dropped_partitions=%s",
                 len(res["created_partitions"]), len(res["rolled_days"]), res["dropped_partitions"])
    except Exception as e:
        log.error("maintenance failed: %s", e)
    finally:
        try:
            rds.delete("maint:lock")
        except Exception:
            pass


def main():
    pool = ConnectionPool(DB_URL, min_size=1, max_size=4, kwargs={"row_factory": dict_row}, open=False)
    pool.open(wait=True, timeout=60)
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=30)
    stop = {"v": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(v=True))   # graceful shutdown: finish current job
    try:
        run_migrations(DB_URL)                                    # in case the worker starts before any API replica
    except Exception as e:
        log.error("migrations failed: %s", e)
        raise
    log.info("worker started")
    while not stop["v"]:
        try:
            maybe_maintenance(pool, rds)                          # once per UTC day, Redis-locked (also at startup)
            item = rds.blpop("jobs", timeout=5)
            if item:
                handle(pool, json.loads(item[1]))
        except (redis.ConnectionError, redis.TimeoutError) as e:      # Redis restarted? keep the worker alive
            log.warning("redis problem: %s - retrying", e)
            time.sleep(2)


if __name__ == "__main__":
    main()
