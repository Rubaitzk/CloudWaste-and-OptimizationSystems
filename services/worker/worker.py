"""Analysis worker: reliable Redis queue, RLS-scoped analysis/what-if, alerts, usage snapshots and Prometheus metrics."""
from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pandas as pd
import redis
from prometheus_client import Counter, Gauge, Histogram, start_http_server
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

import analysis as A
from db.maintenance import RAW_RETENTION_DAYS, rollup_dirty, run_maintenance
from db.migrate import run_migrations
from libs import queue as Q
from libs.simcore.whatif import simulate_whatif
from libs import archive
from notifier import send_alert

DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
APP_DB_URL = os.getenv("APP_DATABASE_URL", DB_URL)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
WINDOW_DAYS = int(os.getenv("WINDOW_DAYS", "30"))
NIGHTLY_HOUR = int(os.getenv("NIGHTLY_HOUR_UTC", "1"))
RETENTION_DAYS = int(os.getenv("RAW_RETENTION_DAYS", str(RAW_RETENTION_DAYS)))
WORKER_PORT = int(os.getenv("WORKER_METRICS_PORT", "9100"))
HEARTBEAT_TTL = int(os.getenv("WORKER_HEARTBEAT_TTL", "30"))
REAP_INTERVAL = int(os.getenv("WORKER_REAP_INTERVAL", "60"))
ALERT_INTERVAL = int(os.getenv("ALERT_INTERVAL", "60"))
COLLECTOR_SILENT_MIN = int(os.getenv("COLLECTOR_SILENT_MINUTES", "15"))
HOST = socket.gethostname()
logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","worker":"' + HOST + '","msg":"%(message)s"}')
log = logging.getLogger("worker")

JOB_DURATION = Histogram("cloudwaste_worker_job_duration_seconds", "Worker job duration", ["kind", "status"])
JOBS_TOTAL = Counter("cloudwaste_worker_jobs_total", "Worker jobs completed", ["kind", "status"])
VMS_ANALYZED = Counter("cloudwaste_worker_vms_analyzed_total", "VMs analysed by worker")
CURRENT_JOB_AGE = Gauge("cloudwaste_worker_current_job_age_seconds", "Age of the job currently being processed")
QUEUE_JOBS = Gauge("cloudwaste_worker_queue_jobs", "Waiting jobs observed by worker")
QUEUE_PROCESSING = Gauge("cloudwaste_worker_queue_processing", "Jobs in processing lists")
QUEUE_DEAD = Gauge("cloudwaste_worker_queue_dead", "Dead-letter jobs")

_ADMIN: dict = {}          # admin pool + redis for cross-tenant system jobs (fleet generation); set in main()

STATS_SQL = """
WITH w AS (
  SELECT vm_id, cpu_pct, mem_pct, ts,
         (extract(isodow FROM ts AT TIME ZONE %(tz)s) >= 6
          OR extract(hour FROM ts AT TIME ZONE %(tz)s) < 8
          OR extract(hour FROM ts AT TIME ZONE %(tz)s) >= 20) AS off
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
  coalesce(100.0 * avg((cpu_pct >= 10)::int) FILTER (WHERE off), 0) AS off_busy_pct,
  percentile_cont(%(qs)s::float8[]) WITHIN GROUP (ORDER BY cpu_pct) AS cpu_q,
  percentile_cont(%(qs)s::float8[]) WITHIN GROUP (ORDER BY mem_pct) AS mem_q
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


@contextmanager
def tenant_tx(pool, tenant_id: int):
    with pool.connection() as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            yield conn


def load_catalog(c) -> pd.DataFrame:
    rows = c.execute("SELECT * FROM price_catalog").fetchall()
    df = pd.DataFrame(rows)
    return df.set_index("instance_type").astype({"hourly_usd": float})


def tenant_timezone(c, tenant) -> str:
    row = c.execute("SELECT timezone FROM tenants WHERE id=%s", (tenant,)).fetchone()
    return (row["timezone"] if row and row.get("timezone") else "UTC")


def load_stats(c, tenant, tz_name="UTC") -> pd.DataFrame:
    rows = c.execute(STATS_SQL, {"t": tenant, "days": WINDOW_DAYS, "tz": tz_name, "qs": A.QUANTILES}).fetchall()
    df = pd.DataFrame(rows)
    for col in df.columns.difference(["vm_id", "instance_type", "env", "cpu_q", "mem_q"]):
        df[col] = df[col].astype(float)
    return df


def load_vm_models(c, tenant) -> list[dict]:
    rows = c.execute(
        "SELECT v.vm_id, v.instance_type, v.env, v.owner, m.seed, m.profile, m.need_cpu, m.need_mem, m.phase "
        "FROM vms v JOIN vm_model m ON m.tenant_id = v.tenant_id AND m.vm_id = v.vm_id "
        "WHERE v.tenant_id = %s ORDER BY v.vm_id", (tenant,)
    ).fetchall()
    return [dict(r) for r in rows]


def load_window_timestamps(c, tenant) -> list:
    rows = c.execute(
        "SELECT DISTINCT ts FROM metrics WHERE tenant_id=%(t)s "
        "AND ts >= (SELECT max(ts) FROM metrics WHERE tenant_id=%(t)s) - make_interval(days=>%(days)s) "
        "ORDER BY ts", {"t": tenant, "days": WINDOW_DAYS}
    ).fetchall()
    return [r["ts"] for r in rows]


def add_risk(c, tenant, plan) -> pd.DataFrame:
    if plan.empty or "risk_pct" in plan:
        return plan
    r = c.execute(RISK_SQL, {"t": tenant, "days": WINDOW_DAYS, "ids": list(plan.vm_id),
                             "cr": list(plan.cpu_ratio), "mr": list(plan.mem_ratio)}).fetchall()
    risk = {x["vm_id"]: float(x["risk"]) for x in r}
    plan = plan.copy()
    plan["risk_pct"] = plan.vm_id.map(risk).fillna(0.0)
    return plan


def _snapshot_usage(c, tenant) -> int:
    """Upsert today's monitored-VM snapshot (distinct VMs reporting in the last 24h)."""
    row = c.execute(
        "SELECT count(DISTINCT vm_id) AS n FROM metrics WHERE tenant_id=%s AND ts >= now() - interval '24 hours'",
        (tenant,),
    ).fetchone()
    n = int(row["n"] if row else 0)
    day = datetime.now(timezone.utc).date()
    c.execute(
        "INSERT INTO usage_events(tenant_id, kind, qty, effective_date) VALUES (%s, 'monitored_vms', %s, %s) "
        "ON CONFLICT (tenant_id, effective_date) WHERE kind='monitored_vms' "
        "DO UPDATE SET qty = EXCLUDED.qty, created_at = now()",
        (tenant, n, day),
    )
    return n


def run_analysis(pool, tenant) -> int:
    cfg = A.default_cfg()
    alert = None
    with tenant_tx(pool, tenant) as c:
        cat = load_catalog(c)
        tz = tenant_timezone(c, tenant)
        stats = load_stats(c, tenant, tz)
        if stats.empty:
            return 0
        stats["classification"] = A.classify(stats, cfg)
        stats["monthly_cost"] = stats.instance_type.map(lambda t: A.monthly_cost(t, cat))
        plans = {"S1": A.plan_s1(stats, cat, cfg), "S2": A.plan_s2(stats, cat, cfg), "S3": A.plan_s3(stats, cat, cfg)}
        plans = {k: add_risk(c, tenant, p) for k, p in plans.items()}

        waste = stats[stats.classification.isin(["idle", "over-provisioned"])]
        waste_vms = int(len(waste))
        waste_cost = round(float(waste.monthly_cost.sum()), 2) if waste_vms else 0.0
        prev = c.execute(
            "SELECT last_analysis_at, last_waste_vms, last_waste_cost FROM alert_state WHERE tenant_id=%s", (tenant,)
        ).fetchone()
        if prev and (waste_vms > int(prev["last_waste_vms"]) or waste_cost > float(prev["last_waste_cost"]) + 0.01):
            detail = {"waste_vms_before": int(prev["last_waste_vms"]), "waste_vms_after": waste_vms,
                      "waste_cost_before": float(prev["last_waste_cost"]), "waste_cost_after": waste_cost}
            msg = (f"New waste found for tenant {tenant}: {waste_vms} idle/over-provisioned VMs "
                   f"(${waste_cost:,.2f}/month), up from {prev['last_waste_vms']} (${float(prev['last_waste_cost']):,.2f}).")
            row = c.execute(
                "INSERT INTO alerts(tenant_id, kind, severity, message, dedupe_key, details) "
                "VALUES (%s,'new_waste','warning',%s,%s,%s) ON CONFLICT (tenant_id, kind, dedupe_key) DO NOTHING RETURNING id",
                (tenant, msg, f"analysis:{datetime.now(timezone.utc).isoformat()}", Jsonb(detail)),
            ).fetchone()
            if row:
                alert = (f"CloudWaste: new waste detected (tenant {tenant})", msg)
        c.execute(
            "INSERT INTO alert_state(tenant_id, last_analysis_at, last_waste_vms, last_waste_cost, updated_at) "
            "VALUES (%s, now(), %s, %s, now()) ON CONFLICT (tenant_id) DO UPDATE SET "
            "last_analysis_at=EXCLUDED.last_analysis_at, last_waste_vms=EXCLUDED.last_waste_vms, "
            "last_waste_cost=EXCLUDED.last_waste_cost, updated_at=now()",
            (tenant, waste_vms, waste_cost),
        )

        c.execute("DELETE FROM findings WHERE tenant_id=%s", (tenant,))
        c.execute("DELETE FROM recommendations WHERE tenant_id=%s", (tenant,))
        c.cursor().executemany(
            "INSERT INTO findings(tenant_id,vm_id,classification,avg_cpu,p95_cpu,peak_cpu,avg_mem,peak_mem,monthly_cost) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(tenant, r.vm_id, r.classification, r.avg_cpu, r.p95_cpu, r.peak_cpu, r.avg_mem, r.peak_mem, r.monthly_cost) for r in stats.itertuples()])
        for s, p in plans.items():
            c.cursor().executemany(
                "INSERT INTO recommendations(tenant_id,vm_id,strategy,current_type,recommended,monthly_saving,perf_risk_pct) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                [(tenant, r.vm_id, s, r.current_type, r.recommended, round(r.saving, 2), r.risk_pct) for r in p.itertuples()])
        c.execute("DELETE FROM vm_stats WHERE tenant_id=%s", (tenant,))
        c.cursor().executemany(
            "INSERT INTO vm_stats(tenant_id,vm_id,instance_type,env,n,days,avg_cpu,p95_cpu,p99_cpu,peak_cpu,avg_mem,p95_mem,"
            "p99_mem,peak_mem,pct_sat,off_avg,off_peak,off_busy_pct,cpu_q,mem_q) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(tenant, r.vm_id, r.instance_type, r.env, int(r.n), r.days, r.avg_cpu, r.p95_cpu, r.p99_cpu, r.peak_cpu,
              r.avg_mem, r.p95_mem, r.p99_mem, r.peak_mem, r.pct_sat, r.off_avg, r.off_peak, r.off_busy_pct,
              [float(x) for x in r.cpu_q], [float(x) for x in r.mem_q]) for r in stats.itertuples()])
        _snapshot_usage(c, tenant)
    if alert:
        send_alert(*alert)
    return len(stats)


def run_whatif(pool, tenant, strategy, config: dict | None = None) -> int:
    """FR7: re-run the deterministic demand model with the recommended capacities/schedule, plus replay cross-check.

    strategy "custom" takes a sandbox configuration (thresholds, sizing S1/S2/none, schedule, envs, excluded VMs)."""
    t0 = time.time()
    if strategy == "custom":
        return run_custom_whatif(pool, tenant, config or {}, t0)
    cfg = A.default_cfg()
    with tenant_tx(pool, tenant) as c:
        cat = load_catalog(c)
        tz = tenant_timezone(c, tenant)
        stats = load_stats(c, tenant, tz)
        if stats.empty:
            return 0
        stats["classification"] = A.classify(stats, cfg)
        if strategy not in ("S1", "S2", "S3"):
            raise ValueError(f"unknown strategy {strategy}")
        plan = {"S1": A.plan_s1, "S2": A.plan_s2, "S3": A.plan_s3}[strategy](stats, cat, cfg)
        plan = add_risk(c, tenant, plan)

        before = sum(A.monthly_cost(t, cat) for t in stats.instance_type)
        replay_after = before - float(plan.saving.sum()) if not plan.empty else before
        cur_vcpu = stats.instance_type.map(cat.vcpu)
        used = (stats.avg_cpu / 100 * cur_vcpu).sum()
        new_vcpu = cur_vcpu.copy()
        if not plan.empty and strategy != "S3":
            newtype = dict(zip(plan.vm_id, plan.recommended))
            new_vcpu = pd.Series([cat.loc[newtype.get(v, t), "vcpu"] for v, t in zip(stats.vm_id, stats.instance_type)], index=stats.index)
        changed = set(plan.vm_id) if not plan.empty else set()
        base_sat = stats.loc[~stats.vm_id.isin(changed), "pct_sat"].sum()
        replay_risk = ((plan.risk_pct.sum() if not plan.empty else 0) + base_sat) / len(stats)
        replay_avg_after = 100 * used / new_vcpu.sum() if new_vcpu.sum() else 0.0

        models = load_vm_models(c, tenant)
        timestamps = load_window_timestamps(c, tenant)
        model_ids = {m["vm_id"] for m in models}
        if models and timestamps and set(stats.vm_id).issubset(model_ids):
            catalog = {k: row.to_dict() for k, row in cat.iterrows()}
            if strategy == "S3":
                new_types, scheduled = {}, set(plan.vm_id) if not plan.empty else set()
            else:
                new_types = dict(zip(plan.vm_id, plan.recommended)) if not plan.empty else {}
                scheduled = set()
            res = simulate_whatif(
                [m for m in models if m["vm_id"] in set(stats.vm_id)], timestamps, catalog,
                new_types=new_types, scheduled_off=scheduled, tz_name=tz,
            )
            cost_before, cost_after = res["cost_before"], res["cost_after"]
            avg_before, avg_after = res["avg_cpu_before"], res["avg_cpu_after"]
            p95_before, p95_after = res["p95_cpu_before"], res["p95_cpu_after"]
            risk_before, risk_after = res["perf_risk_before_pct"], res["perf_risk_after_pct"]
            sat_before, sat_after = res["saturated_before_pct"], res["saturated_after_pct"]
            changed_n = res["vms_changed"]
            mode = "resimulated"
            note = "cost/resource figures measured by re-running the hidden demand model; replay cross-check stored"
        else:
            cost_before, cost_after = round(before, 2), round(replay_after, 2)
            avg_before, avg_after = round(100 * used / cur_vcpu.sum(), 2) if cur_vcpu.sum() else 0.0, round(replay_avg_after, 2)
            p95_before = p95_after = None
            risk_before = risk_after = round(replay_risk, 2)
            sat_before = sat_after = None
            changed_n = len(changed)
            mode = "replay_fallback"
            note = "hidden vm_model data unavailable; fell back to stored-sample replay"

        ms = int((time.time() - t0) * 1000)
        c.execute(
            "INSERT INTO whatif_runs(tenant_id,strategy,cost_before,cost_after,avg_cpu_before,avg_cpu_after,"
            "perf_risk_before_pct,perf_risk_after_pct,avg_cpu_p95_before,avg_cpu_p95_after,"
            "saturated_before_pct,saturated_after_pct,vms_changed,duration_ms,"
            "replay_cost_after,replay_avg_cpu_after,replay_risk_after_pct,simulation_mode,notes) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, strategy, round(cost_before, 2), round(cost_after, 2), round(avg_before, 2), round(avg_after, 2),
             round(risk_before, 2) if risk_before is not None else None, round(risk_after, 2),
             round(p95_before, 2) if p95_before is not None else None, round(p95_after, 2) if p95_after is not None else None,
             round(sat_before, 2) if sat_before is not None else None, round(sat_after, 2) if sat_after is not None else None,
             changed_n, ms, round(replay_after, 2), round(replay_avg_after, 2), round(replay_risk, 2), mode, note),
        )
    return len(stats)


def run_custom_whatif(pool, tenant, config: dict, t0: float) -> int:
    cfg = A.sandbox_cfg(config.get("thresholds"))
    sizing, schedule = config.get("sizing", "S2"), bool(config.get("schedule", True))
    with tenant_tx(pool, tenant) as c:
        cat = load_catalog(c)
        tz = tenant_timezone(c, tenant)
        stats = load_stats(c, tenant, tz)
        if stats.empty:
            return 0
        plan = A.plan_custom(stats, cat, cfg, sizing, schedule, config.get("envs"), config.get("exclude"))
        new_types = {r.vm_id: r.new_type for r in plan.itertuples() if r.new_type != r.current_type}
        scheduled = set(plan.loc[plan.scheduled, "vm_id"])
        est = A.summarize_plan(plan)
        models = load_vm_models(c, tenant)
        timestamps = load_window_timestamps(c, tenant)
        if models and timestamps and set(stats.vm_id).issubset({m["vm_id"] for m in models}):
            catalog = {k: row.to_dict() for k, row in cat.iterrows()}
            vals = simulate_whatif([m for m in models if m["vm_id"] in set(stats.vm_id)], timestamps, catalog,
                                   new_types=new_types, scheduled_off=scheduled, tz_name=tz)
            mode = "resimulated"
        else:
            mode = "replay_fallback"
            vals = {"cost_before": est["cost_before"], "cost_after": est["cost_after"], "avg_cpu_before": None,
                    "avg_cpu_after": None, "perf_risk_before_pct": None, "perf_risk_after_pct": est["risk_pct"],
                    "p95_cpu_before": None, "p95_cpu_after": None, "saturated_before_pct": None,
                    "saturated_after_pct": None, "vms_changed": est["vms_changed"]}
        ms = int((time.time() - t0) * 1000)
        c.execute(
            "INSERT INTO whatif_runs(tenant_id,strategy,cost_before,cost_after,avg_cpu_before,avg_cpu_after,"
            "perf_risk_before_pct,perf_risk_after_pct,avg_cpu_p95_before,avg_cpu_p95_after,saturated_before_pct,"
            "saturated_after_pct,vms_changed,duration_ms,replay_cost_after,replay_risk_after_pct,simulation_mode,notes,config) "
            "VALUES (%s,'custom',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, vals["cost_before"], vals["cost_after"], vals["avg_cpu_before"], vals["avg_cpu_after"],
             vals["perf_risk_before_pct"], vals["perf_risk_after_pct"], vals["p95_cpu_before"], vals["p95_cpu_after"],
             vals["saturated_before_pct"], vals["saturated_after_pct"], vals["vms_changed"], ms, est["cost_after"],
             est["risk_pct"], mode, "sandbox configuration; replay columns hold the sandbox estimate", Jsonb(config)),
        )
    return len(stats)


def generate_fleet(admin_pool, rds, job) -> int:
    """Sign-up: create the company's simulated fleet (inventory, hidden demand model, 14 days of 5-minute samples),
    roll up the finished days and report progress in Redis. Uses the admin pool because COPY is not allowed through
    row-level security; it only ever writes rows for job["tenant_id"]."""
    from db.maintenance import ensure_metrics_partitions, rollup_tenant_day
    from libs.simcore import fleetgen
    from libs.simcore.model import sample as sim_sample
    tenant = int(job["tenant_id"])
    key = f"signup:{tenant}"
    fleet = fleetgen.make_company_fleet(int(job["vms"]), int(job.get("seed", tenant)), job.get("mix"),
                                        float(job.get("devtest_share", 0.3)))
    days = float(job.get("days", 14))
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % 5)
    stamps = [now - timedelta(minutes=5 * i) for i in range(int(days * 24 * 12), -1, -1)]
    rds.set(key, json.dumps({"stage": "inventory", "pct": 5}), ex=3600)
    with admin_pool.connection() as c:
        with c.transaction():
            ensure_metrics_partitions(c, stamps[0].date(), stamps[-1].date())
            with c.cursor() as cur:
                cur.executemany("INSERT INTO vms(tenant_id,vm_id,instance_type,env,owner) VALUES (%s,%s,%s,%s,%s) "
                                "ON CONFLICT (tenant_id,vm_id) DO NOTHING",
                                [(tenant, v["vm_id"], v["instance_type"], v["env"], v["owner"]) for v in fleet])
                cur.executemany("INSERT INTO vm_model(tenant_id,vm_id,seed,profile,need_cpu,need_mem,phase) "
                                "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,vm_id) DO NOTHING",
                                [(tenant, v["vm_id"], v["seed"], v["profile"], v["need_cpu"], v["need_mem"], v["phase"])
                                 for v in fleet])
        step = max(1, len(fleet) // 20)
        for k, vm in enumerate(fleet):
            with c.transaction():
                with c.cursor() as cur:
                    with cur.copy("COPY metrics (tenant_id, vm_id, ts, cpu_pct, mem_pct) FROM STDIN") as cp:
                        for ts in stamps:
                            cpu, mem = sim_sample(vm, ts)
                            cp.write_row((tenant, vm["vm_id"], ts, cpu, mem))
            if k % step == 0:
                rds.set(key, json.dumps({"stage": "history", "pct": 5 + int(75 * (k + 1) / len(fleet))}), ex=3600)
        rds.set(key, json.dumps({"stage": "rollups", "pct": 82}), ex=3600)
        with c.transaction():
            for d in sorted({t.date() for t in stamps if t.date() < now.date()}):
                rollup_tenant_day(c, [tenant], d)
            c.execute("UPDATE tenants SET last_ingest_at = now() WHERE id = %s", (tenant,))
    rds.set(key, json.dumps({"stage": "analysis", "pct": 90}), ex=3600)
    return len(fleet)


def run_report(pool, tenant) -> int:
    """Scheduled monthly report: PDF of the current findings, e-mailed and stored in object storage."""
    from libs.report import build_pdf
    with tenant_tx(pool, tenant) as c:
        name = c.execute("SELECT coalesce(display_name, name) AS name FROM tenants WHERE id=%s", (tenant,)).fetchone()["name"]
        findings = c.execute("SELECT f.*, v.instance_type FROM findings f JOIN vms v ON v.tenant_id=f.tenant_id AND "
                             "v.vm_id=f.vm_id WHERE f.tenant_id=%s", (tenant,)).fetchall()
        recs = c.execute("SELECT * FROM recommendations WHERE tenant_id=%s", (tenant,)).fetchall()
        alerts = c.execute("SELECT kind, severity, message FROM alerts WHERE tenant_id=%s ORDER BY created_at DESC LIMIT 15",
                           (tenant,)).fetchall()
    if not findings:
        return 0
    pdf = build_pdf(name, findings, recs, alerts)
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    if archive.enabled():
        archive.store(f"reports/tenant={tenant}/{month}.pdf", pdf)
    if send_alert(f"CloudWaste monthly report {month}: {name}", "The monthly waste and savings report is attached.",
                  attachment=(f"cloudwaste-{month}.pdf", pdf)) == "error":
        raise RuntimeError("monthly report e-mail failed")
    return len(findings)


def enqueue_for_all(admin_pool, rds, kind: str) -> int:
    """Queue one job of this kind for every tenant that has analysed data or samples."""
    with admin_pool.connection() as c:
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM tenants t WHERE EXISTS (SELECT 1 FROM vms v WHERE v.tenant_id = t.id) ORDER BY id").fetchall()]
    for tenant in ids:
        Q.enqueue(rds, {"kind": kind, "tenant_id": tenant})
    return len(ids)


def maybe_scheduled(admin_pool, rds, now: datetime | None = None):
    """Nightly analysis of every tenant at 01:00 UTC; monthly reports on the first day of the month."""
    now = now or datetime.now(timezone.utc)
    if now.hour != NIGHTLY_HOUR:
        return
    if rds.set(f"nightly:{now.date().isoformat()}", 1, nx=True, ex=2 * 86400):
        log.info("nightly analysis queued tenants=%s", enqueue_for_all(admin_pool, rds, "analyze"))
    if now.day == 1 and rds.set(f"monthly:{now.strftime('%Y-%m')}", 1, nx=True, ex=40 * 86400):
        log.info("monthly reports queued tenants=%s", enqueue_for_all(admin_pool, rds, "report"))


def handle(pool, job, worker_id=None):
    kind, tenant = job["kind"], job["tenant_id"]
    t0 = time.time()
    status, note, n = "ok", None, 0
    try:
        if kind == "analyze":
            n = run_analysis(pool, tenant)
        elif kind == "generate":
            generate_fleet(_ADMIN["pool"], _ADMIN["rds"], job)
            n = run_analysis(pool, tenant)
            _ADMIN["rds"].set(f"signup:{tenant}", json.dumps({"stage": "ready", "pct": 100}), ex=3600)
        elif kind == "report":
            n = run_report(pool, tenant)
        else:
            n = run_whatif(pool, tenant, job["strategy"], job.get("config"))
    except Exception as e:
        status, note = "error", str(e)[:300]
        log.error("job failed kind=%s tenant=%s err=%s", kind, tenant, e)
    ms = int((time.time() - t0) * 1000)
    JOB_DURATION.labels(kind, status).observe(ms / 1000.0)
    JOBS_TOTAL.labels(kind, status).inc()
    if status == "ok" and kind == "analyze":
        VMS_ANALYZED.inc(n)
    try:
        with pool.connection() as c:
            with c.transaction():
                c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant),))
                c.execute(
                    "INSERT INTO job_log(tenant_id,kind,status,queued_at,finished_at,duration_ms,vms,worker,note,attempts,job_id) "
                    "VALUES (%s,%s,%s,to_timestamp(%s),now(),%s,%s,%s,%s,%s,%s)",
                    (tenant, kind, status, job.get("queued_at", time.time()), ms, n, HOST, note, int(job.get("attempts", 0)) + 1,
                     job.get("id")),
                )
    except Exception as e:
        log.error("job_log insert failed kind=%s tenant=%s err=%s", kind, tenant, e)
    log.info("job kind=%s tenant=%s status=%s vms=%s ms=%s attempt=%s", kind, tenant, status, n, ms, int(job.get("attempts", 0)) + 1)
    return status == "ok", note, n


def maybe_maintenance(admin_pool, rds):
    today = datetime.now(timezone.utc).date().isoformat()
    if rds.get("maint:last_day") == today:
        return
    if not rds.set("maint:lock", 1, nx=True, ex=900):
        return
    try:
        if rds.get("maint:last_day") == today:
            return
        with admin_pool.connection() as c:
            with c.transaction():
                res = run_maintenance(c, retention_days=RETENTION_DAYS,
                                      archive=archive.archive_day if archive.enabled() else None)
        if archive.enabled():
            archive.expire(datetime.now(timezone.utc).date())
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


def maybe_rollup_dirty(admin_pool, rds):
    """At most every 5 minutes across all workers: roll up back-filled (tenant, day) pairs."""
    if not rds.set("maint:dirty:throttle", 1, nx=True, ex=300):
        return
    try:
        with admin_pool.connection() as c:
            with c.transaction():
                n = rollup_dirty(c)
        if n:
            log.info("rolled up back-filled tenant-days pairs=%s", n)
    except Exception as e:
        log.error("dirty roll-up failed: %s", e)


def maybe_reap(rds):
    if not rds.set("queue:reaper:lock", 1, nx=True, ex=30):
        return
    try:
        res = Q.reap_orphans(rds)
        if res["requeued"] or res["dead"]:
            log.warning("orphan reaper requeued=%s dead=%s", res["requeued"], res["dead"])
    finally:
        try:
            rds.delete("queue:reaper:lock")
        except Exception:
            pass


def maybe_usage_snapshot(admin_pool, rds):
    today = datetime.now(timezone.utc).date().isoformat()
    if rds.get("usage:last_day") == today:
        return
    if not rds.set("usage:lock", 1, nx=True, ex=300):
        return
    try:
        if rds.get("usage:last_day") == today:
            return
        with admin_pool.connection() as c:
            tenants = c.execute("SELECT id FROM tenants ORDER BY id").fetchall()
            for t in tenants:
                row = c.execute(
                    "SELECT count(DISTINCT vm_id) AS n FROM metrics WHERE tenant_id=%s AND ts >= now() - interval '24 hours'",
                    (t["id"],),
                ).fetchone()
                c.execute(
                    "INSERT INTO usage_events(tenant_id, kind, qty, effective_date) VALUES (%s,'monitored_vms',%s,%s) "
                    "ON CONFLICT (tenant_id, effective_date) WHERE kind='monitored_vms' DO UPDATE SET qty=EXCLUDED.qty",
                    (t["id"], int(row["n"]), datetime.now(timezone.utc).date()),
                )
        rds.set("usage:last_day", today, ex=2 * 86400)
    except Exception as e:
        log.error("usage snapshot failed: %s", e)
    finally:
        try:
            rds.delete("usage:lock")
        except Exception:
            pass


def maybe_alerts(admin_pool, rds):
    if not rds.set("alerts:lock", 1, nx=True, ex=30):
        return
    try:
        with admin_pool.connection() as c:
            rows = c.execute(
                "SELECT t.id, t.name, t.last_ingest_at, t.created_at, "
                "coalesce(t.last_ingest_at, m.max_ts) AS last_contact "
                "FROM tenants t LEFT JOIN LATERAL "
                "(SELECT max(ts) AS max_ts FROM metrics WHERE tenant_id = t.id) m ON true"
            ).fetchall()
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=COLLECTOR_SILENT_MIN)
            for t in rows:
                last_contact = t["last_contact"] or t["created_at"]
                if last_contact and last_contact < cutoff:
                    dedupe = "silent:" + last_contact.isoformat()
                    msg = (f"Collector silent for tenant {t['name']} (id={t['id']}): last contact "
                           f"{last_contact.isoformat()} is older than {COLLECTOR_SILENT_MIN} minutes.")
                    inserted = c.execute(
                        "INSERT INTO alerts(tenant_id, kind, severity, message, dedupe_key) "
                        "VALUES (%s,'collector_silent','warning',%s,%s) "
                        "ON CONFLICT (tenant_id, kind, dedupe_key) DO NOTHING RETURNING id",
                        (t["id"], msg, dedupe),
                    ).fetchone()
                    if inserted:
                        send_alert(f"CloudWaste: collector silent (tenant {t['id']})", msg)
        maybe_usage_snapshot(admin_pool, rds)
    except Exception as e:
        log.error("alert scheduler failed: %s", e)
    finally:
        try:
            rds.delete("alerts:lock")
        except Exception:
            pass


def heartbeat_loop(rds, worker_id, stop, ttl):
    interval = max(2.0, ttl / 5.0)
    while not stop.is_set():
        try:
            Q.touch_heartbeat(rds, worker_id, ttl)
        except Exception as e:
            log.warning("heartbeat failed: %s", e)
        stop.wait(interval)


def main():
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    run_migrations(DB_URL)
    admin_pool = ConnectionPool(DB_URL, min_size=1, max_size=4, kwargs={"row_factory": dict_row}, open=False)
    admin_pool.open(wait=True, timeout=60)
    app_pool = ConnectionPool(APP_DB_URL, min_size=1, max_size=6, kwargs={"row_factory": dict_row}, open=False)
    app_pool.open(wait=True, timeout=60)
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=30)
    _ADMIN.update(pool=admin_pool, rds=rds)
    worker_id = f"{HOST}:{os.getpid()}:{secrets.token_hex(4)}"
    try:
        start_http_server(WORKER_PORT)
    except Exception as e:
        log.warning("metrics server failed to start on %s: %s", WORKER_PORT, e)
    Q.touch_heartbeat(rds, worker_id, HEARTBEAT_TTL)
    hb_stop = threading.Event()
    threading.Thread(target=heartbeat_loop, args=(rds, worker_id, hb_stop, HEARTBEAT_TTL), daemon=True).start()
    log.info("worker started id=%s version=%s s2_headroom=%s", worker_id, os.getenv("APP_VERSION", "1.0"), os.getenv("S2_HEADROOM", "1.20"))
    last_reap = 0.0
    last_alert = 0.0
    try:
        while not stop.is_set():
            try:
                maybe_maintenance(admin_pool, rds)
                maybe_scheduled(admin_pool, rds)
                maybe_rollup_dirty(admin_pool, rds)
                now = time.time()
                if now - last_reap >= REAP_INTERVAL or last_reap == 0:
                    maybe_reap(rds)
                    last_reap = now
                if now - last_alert >= ALERT_INTERVAL or last_alert == 0:
                    maybe_alerts(admin_pool, rds)
                    last_alert = now
                qstats = Q.queue_stats(rds)
                QUEUE_JOBS.set(qstats["queue_length"])
                QUEUE_PROCESSING.set(qstats["processing"])
                QUEUE_DEAD.set(qstats["dead"])
                raw = Q.claim(rds, worker_id, timeout=1)
                if not raw:
                    continue
                CURRENT_JOB_AGE.set(0)
                try:
                    job = json.loads(raw)
                except ValueError:
                    Q.ack(rds, worker_id, raw)
                    Q.requeue_or_dead(rds, raw, "invalid json")
                    continue
                ok, note, _ = handle(app_pool, job, worker_id)
                dead = False
                if not ok:                       # requeue before ack: a crash in between duplicates, never loses
                    dead = Q.requeue_or_dead(rds, raw, note or "job failed")
                Q.ack(rds, worker_id, raw)
                if not ok:
                    if dead:
                        log.error("job moved to dead-letter kind=%s tenant=%s attempts=%s note=%s",
                                  job.get("kind"), job.get("tenant_id"), int(job.get("attempts", 0)) + 1, note)
                        try:
                            with app_pool.connection() as c:
                                with c.transaction():
                                    c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(job.get("tenant_id", 0)),))
                                    c.execute(
                                        "INSERT INTO job_log(tenant_id,kind,status,queued_at,finished_at,duration_ms,vms,worker,note,attempts,job_id) "
                                        "VALUES (%s,%s,'dead',to_timestamp(%s),now(),0,0,%s,%s,%s,%s)",
                                        (job.get("tenant_id"), job.get("kind"), job.get("queued_at", time.time()), HOST,
                                         f"moved to jobs:dead: {note}", int(job.get("attempts", 0)) + 1, job.get("id")),
                                    )
                        except Exception:
                            pass
                CURRENT_JOB_AGE.set(0)
            except (redis.ConnectionError, redis.TimeoutError) as e:
                log.warning("redis problem: %s - retrying", e)
                time.sleep(2)
            except Exception as e:
                log.error("worker loop error: %s", e)
                time.sleep(1)
    finally:
        hb_stop.set()
        Q.clear_heartbeat(rds, worker_id)
        try:
            app_pool.close(); admin_pool.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
